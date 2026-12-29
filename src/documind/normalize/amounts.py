"""Parse money amounts as printed on receipts and invoices, without guessing.

Formats understood:

| Printed            | Style          | Value     | Notes                                   |
|--------------------|----------------|-----------|-----------------------------------------|
| `1,476.00`         | international  | 1476.00   | comma groups thousands, point decimals  |
| `1.476,00`         | european       | 1476.00   | point groups thousands, comma decimals  |
| `1,23,456.78`      | indian         | 123456.78 | lakh/crore grouping: 3 digits, then 2s  |
| `12,50`            | european       | 12.50     | one comma + 2 digits = decimal comma    |
| `1,234`            | ambiguous      | 1234      | 1234 or 1.234? flagged `ambiguous`      |
| `9950`             | plain          | 9950      | `no_decimal_separator`: was it 99.50?   |
| `(12.50)`, `12.50-`, `-12.50`, `12.50 CR` | | -12.50 | refunds, returns, credit notes |
| `Rs. 1,800`, `₹1,800`, `INR 1,800` | | 1800 | currency INR                          |
| `$12.00`           |                | 12.00     | currency unknown (USD, CAD, AUD, SGD...) |

What this module deliberately does NOT do:
- **Repair OCR confusions** (`O`->`0`, `l`->`1`). That happens in a separate, logged step, so
  every change to what was read stays visible (proposal E.2).
- **Decide that `9950` "must be" 99.50.** It flags the missing separator; a range check or an
  arithmetic rule with context decides later.
- **Pick a currency from the user's location.** A currency is reported only when it is
  printed. `$` alone stays unknown.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal

# Longest markers first, so "US$" wins over "$" and "Rs." over "Rs".
CURRENCY_MARKERS: tuple[tuple[str, str | None], ...] = (
    ("US$", "USD"),
    ("USD", "USD"),
    ("INR", "INR"),
    ("Rs.", "INR"),
    ("Rs", "INR"),
    ("₹", "INR"),
    ("EUR", "EUR"),
    ("€", "EUR"),
    ("GBP", "GBP"),
    ("£", "GBP"),
    ("$", None),
)
_MINUS = ("-", "−")  # hyphen-minus and the true minus sign
# Currencies conventionally written with a decimal point, so a printed marker settles the
# "1,800: 1800 or 1.8?" question. EUR is absent on purpose: euro countries differ.
POINT_DECIMAL_CURRENCIES = frozenset({"INR", "USD", "GBP"})
_GROUPS_INTERNATIONAL = re.compile(r"\d{1,3}(?:[,.\s']\d{3})*")
_GROUPS_INDIAN = re.compile(r"\d{1,2}(?:,\d{2})*,\d{3}")


@dataclass(frozen=True, slots=True)
class ParsedAmount:
    value: Decimal
    currency: str | None  # ISO 4217 code, only when printed; None when absent or ambiguous
    style: str  # international | european | indian | plain | ambiguous
    negative: bool
    notes: tuple[str, ...]
    raw: str

    @property
    def ambiguous(self) -> bool:
        return self.style == "ambiguous"


# The deployment's amount locale (ExtractionSettings.decimal_hint), set for the duration of one
# extraction (extraction.extract): "none" for a currency with no cents (ADR-0046).
AMOUNT_LOCALE: ContextVar[str | None] = ContextVar("amount_locale", default=None)
WHOLE = "none"


def parse_amount(text: str, decimal_hint: str | None = None) -> ParsedAmount | None:
    """Return the amount, or None when the text is not a well-formed amount.

    `decimal_hint` ("." or ",") is knowledge from elsewhere on the document, for example that
    every other amount uses a decimal comma. It only settles the `1,234` / `1.234` ambiguity.
    `decimal_hint="none"`: the currency has no cents (rupiah, yen). Dots and commas are
    thousands separators ("20.000" = 20000, "45,500" = 45500, "45.500,00" = 45500), and a value
    with real cents ("61,5", "12.30") is not an amount in that currency: None, so an OCR misread
    that lost digits comes out missing, not wrong. Without a hint, the context's
    AMOUNT_LOCALE applies.
    """
    if decimal_hint is None:
        decimal_hint = AMOUNT_LOCALE.get()
    raw = text
    s = text.strip()
    notes: list[str] = []
    negative = False

    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()
    if s.upper().endswith("CR"):
        negative, s = True, s[:-2].strip()
        notes.append("credit_marker")

    currency, found_marker = None, False
    for _ in range(2):  # a sign may sit before or after the currency marker: "-₹45", "₹-45"
        if s[:1] in _MINUS:
            negative, s = True, s[1:].strip()
        if s[-1:] in _MINUS:
            negative, s = True, s[:-1].strip()
        if not found_marker:
            for marker, code in CURRENCY_MARKERS:
                if s.startswith(marker) or s.endswith(marker):
                    s = (s[len(marker) :] if s.startswith(marker) else s[: -len(marker)]).strip()
                    currency, found_marker = code, True
                    if code is None:
                        notes.append("dollar_symbol_is_ambiguous")
                    break

    if not s or not re.fullmatch(r"\d[\d.,\s']*", s) or not s[-1].isdigit():
        return None
    if decimal_hint is None and currency in POINT_DECIMAL_CURRENCIES:
        decimal_hint = "."
        notes.append("decimal_point_implied_by_currency")
    if decimal_hint == WHOLE:
        return _whole(s, raw, currency, negative, notes)
    style, integer, fraction = _split(s, decimal_hint)
    if style is None:
        return None
    if style == "plain" and fraction is None:
        notes.append("no_decimal_separator")
    if fraction is not None and len(fraction) > 2:
        notes.append("more_than_two_decimals")
    if not integer.isdigit() or (fraction is not None and not fraction.isdigit()):
        # A space after the separator ("2, 30", "6. 89": OCR split one number into two words)
        # is not an amount; Decimal() raised InvalidOperation on it (found by E05).
        return None
    value = Decimal(f"{integer}.{fraction}" if fraction else integer)
    return ParsedAmount(-value if negative else value, currency, style, negative, tuple(notes), raw)


def _whole(
    s: str, raw: str, currency: str | None, negative: bool, notes: list[str]
) -> ParsedAmount | None:
    """An amount in a currency with no cents: every group after the first has three digits; a
    final ",00" or ".00" (zero cents, as some tills print) is allowed."""
    parts = re.split(r"[.,]", s.replace(" ", "").replace("'", ""))
    if len(parts) > 1 and set(parts[-1]) == {"0"} and len(parts[-1]) == 2:
        parts = parts[:-1]
    if not parts[0] or any(len(p) != 3 for p in parts[1:]) or not all(p.isdigit() for p in parts):
        return None
    value = Decimal("".join(parts))
    return ParsedAmount(
        -value if negative else value, currency, "whole", negative, (*notes, "whole_units"), raw
    )


def _split(s: str, decimal_hint: str | None) -> tuple[str | None, str, str | None]:
    """(style, integer digits, fraction digits) or (None, ...) when malformed."""
    commas, points = s.count(","), s.count(".")
    if commas and points:
        decimal = "." if s.rfind(".") > s.rfind(",") else ","
        integer_part, fraction = s.rsplit(decimal, 1)
        if s.count(decimal) != 1 or not 1 <= len(fraction) <= 3:
            return None, "", None
        style = _grouping(integer_part, group="," if decimal == "." else ".")
        if style is None:
            return None, "", None
        if style == "international" and decimal == ",":
            style = "european"
        return style, _digits(integer_part), fraction

    separators = commas or points or s.count(" ") or s.count("'")
    if not separators:
        return "plain", s, None
    sep = "," if commas else "." if points else " " if " " in s else "'"
    head, tail = s.rsplit(sep, 1)
    if separators == 1 and len(tail) in (1, 2) and sep in ",.":
        if not head.isdigit():
            return None, "", None
        return ("european" if sep == "," else "plain"), head, tail
    if separators == 1 and len(tail) == 3 and sep in ",.":
        if not head.isdigit() or len(head) > 3:
            return None, "", None
        if decimal_hint == sep:  # the document uses this mark for decimals: 1,234 = 1.234
            return ("european" if sep == "," else "plain"), head, tail
        style = "ambiguous" if decimal_hint is None else "international"
        return style, head + tail, None
    style = _grouping(s, group=sep)
    return (style, _digits(s), None) if style else (None, "", None)


def _grouping(integer_part: str, group: str) -> str | None:
    normalized = integer_part.replace(group, ",") if group != "," else integer_part
    if (
        group == ","
        and _GROUPS_INDIAN.fullmatch(normalized)
        and not _GROUPS_INTERNATIONAL.fullmatch(normalized)
    ):
        return "indian"
    if (
        _GROUPS_INTERNATIONAL.fullmatch(normalized)
        and len({c for c in normalized if not c.isdigit()}) <= 1
    ):
        return "international"
    return None


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


# An amount cell read on its own (ocr/amount_reread.py): a colon or semicolon is its decimal point.
CELL_AMOUNT = re.compile(r"(-?)(\d{1,3}(?:,\d{3})+|\d+)[.:;](\d{2})")


def as_amount(text: str) -> Decimal | None:
    """'12:17' -> 12.17; '1,234.50' -> 1234.50; anything without two decimals -> None."""
    m = CELL_AMOUNT.fullmatch(text.strip().replace(" ", ""))
    if m is None:
        return None
    return Decimal(f"{m[1]}{m[2].replace(',', '')}.{m[3]}")
