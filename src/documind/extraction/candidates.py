"""Find candidate values next to labels: to the right on the same line, else just below.

The value must parse as the field's type (`parse_amount`, `parse_date`, an ID pattern). Filler
words between label and value ("No", "#", ":", a currency code) are skipped; a currency code is
remembered. The search on a line stops at the next label, so "TOTAL 1,476.00 PAID 1,476.00"
gives each label its own value.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from documind.extraction import languages
from documind.extraction.labels import LabelMatch, find_labels, normalize
from documind.extraction.line_items import header_word
from documind.extraction.model import Candidate, Evidence
from documind.extraction.tokens import Line, Token
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date

MONEY_FIELDS = frozenset({"total", "subtotal", "tax", "amount_paid", "service_charge", "discount"})
DATE_FIELDS = frozenset({"date", "due_date"})
ID_FIELDS = frozenset({"document_number", "original_invoice_number", "order_reference"})
WHOLE_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d{1,6}")
CURRENCY_WORDS = {
    "eur": "EUR",
    "inr": "INR",
    "rs": "INR",
    "₹": "INR",
    "usd": "USD",
    "gbp": "GBP",
    "€": "EUR",
    "£": "GBP",
    "$": None,
}
FILLERS = frozenset({"no", "nr", "number", "#", ":", "-", "num", "amount", "amt"})
RATE = re.compile(r"\(?@?(\d{1,2}(?:[.,]\d{1,2})?)\s*%\)?")
DOCUMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_.]*")


@dataclass(frozen=True)
class Settings:
    date_order: str | None = None  # "DMY" or "MDY"; never guessed
    date_order_source: str = "configuration"  # "document" (another date proved it) or config
    decimal_hint: str | None = None  # "." or ","
    fields: frozenset[str] | None = None  # the labels this document type reads (Stage 6.2)


def find_candidates(
    lines: Sequence[Line], settings: Settings
) -> tuple[list[Candidate], list[LabelMatch]]:
    """Every candidate on the page, plus every label match (needed to find line items)."""
    candidates, all_matches = [], []
    in_language = languages.LANGUAGE.get() is not None
    for line in lines:
        matches = _without_column_headings(line, find_labels(line, settings.fields))
        all_matches += matches
        if in_language and _is_summary_heading(line, matches):
            candidates += _summary_row(lines, line, matches, settings)
            continue
        for k, match in enumerate(matches):
            stop = matches[k + 1].tokens[0] if k + 1 < len(matches) else None
            after = list(match.line.tokens[match.end :])
            if stop is not None:
                after = after[: after.index(stop)]
            found = _value_in(match, after, "right_of_label", settings)
            if found is None:
                below = _tokens_below(match, lines, settings.fields)
                found = _value_in(match, below, "below_label", settings) if below else None
            if found is not None:
                candidates.append(found)
    return candidates, all_matches


def _is_summary_heading(line: Line, matches: list[LabelMatch]) -> bool:
    """ "Nettobetrag / MwSt-Betrag / MwSt-% / Endbetrag": the headings of the totals table, two
    or more money labels and no number."""
    money = {m.field for m in matches if m.field in MONEY_FIELDS}
    return len(money) >= 2 and not any(ch.isdigit() for t in line.tokens for ch in t.text)


def _summary_row(
    lines: Sequence[Line], heading: Line, matches: list[LabelMatch], settings: Settings
) -> list[Candidate]:
    """The amounts of the totals table: one row per tax rate, then their sum, so the *last* row
    of numbers is the document's. Each heading takes the amount that overlaps it; one that
    overlaps none gets nothing."""
    last = None
    for line in lines[heading.index + 1 :]:
        amounts = [t for t in line.tokens if parse_amount(t.text) is not None]
        if 2 * len(amounts) <= len(line.tokens):
            break
        last = line
    if last is None:
        return []
    found = []
    for match in matches:
        if match.field not in MONEY_FIELDS:
            continue
        box = match.tokens[0].box.union(match.tokens[-1].box)
        under = [t for t in last.tokens if t.box.x0 < box.x1 and t.box.x1 > box.x0]
        candidate = _money_in(match, under, "summary_table", settings)
        if candidate is not None:
            found.append(candidate)
    return found


AMOUNT_WORDS = frozenset({"price", "amount", "value"})  # "Total Price", "VAT amount"


def _without_column_headings(line: Line, matches: list[LabelMatch]) -> list[LabelMatch]:
    """The matches, without money labels that are column headings of the item table.

    "Product Name / Unit Price / Quantity / Total Price": its "Total" took the first row's amount
    as the document's total, which then conflicted with the real one. A line is a heading when it
    has no digit and no colon, and names another column (description, quantity or unit price)
    outside the money labels. "Total Price" alone on a line stays a label."""
    money = [m for m in matches if m.field in MONEY_FIELDS]
    if not money or any(ch.isdigit() or ch == ":" for t in line.tokens for ch in t.text):
        return matches
    own = set()
    for m in money:
        own |= {t.id for t in m.tokens}
        if m.end < len(line.tokens) and normalize(line.tokens[m.end].text) in AMOUNT_WORDS:
            own.add(line.tokens[m.end].id)
    columns = {header_word(t) for t in line.tokens if t.id not in own}
    if not columns & {"description", "quantity", "unit_price"}:
        return matches
    return [m for m in matches if m.field not in MONEY_FIELDS]


def _tokens_below(
    match: LabelMatch, lines: Sequence[Line], fields: frozenset[str] | None = None
) -> list[Token]:
    index = match.line.index + 1
    if index >= len(lines):
        return []
    label_box = match.tokens[0].box.union(match.tokens[-1].box)
    below = lines[index]
    if find_labels(below, fields):
        # The next line belongs to another field ("VAT 23% 2,621.01" under "Subtotal"). Taking
        # its number gave a wrong subtotal in E18 when OCR dropped the subtotal's own value.
        return []
    gap = below.box.y0 - match.line.box.y1
    if gap > 1.5 * match.line.box.height:
        return []
    reach_left = label_box.x0 - 0.5 * label_box.width
    reach_right = label_box.x1 + 2.0 * label_box.width
    return [t for t in below.tokens if t.box.x1 >= reach_left and t.box.x0 <= reach_right]


def _value_in(
    match: LabelMatch, tokens: Sequence[Token], rule: str, settings: Settings
) -> Candidate | None:
    if match.field in MONEY_FIELDS:
        return _money_in(match, tokens, rule, settings)
    for i, token in enumerate(tokens):
        word = normalize(token.text)
        if word in CURRENCY_WORDS or word in FILLERS or not word:
            continue
        if match.field in DATE_FIELDS:
            for size in (1, 2, 3):
                chunk = tokens[i : i + size]
                text = " ".join(t.text for t in chunk)
                parsed = parse_date(text, order_hint=settings.date_order)
                if parsed is not None:
                    notes = [f"date_order:{parsed.order}"]
                    if parsed.decided_by == "hint":
                        notes.append(f"date_order_from_{settings.date_order_source}")
                    return _candidate(
                        match,
                        parsed.value,
                        text,
                        list(chunk),
                        rule,
                        notes,
                        readings=parsed.readings,
                    )
            continue
        if match.field == "total_quantity":
            if WHOLE_NUMBER.fullmatch(token.text):
                value = Decimal(token.text.replace(",", ""))
                return _candidate(match, value, token.text, [token], rule, [])
            return None
        if match.field in ID_FIELDS:
            if (
                DOCUMENT_ID.fullmatch(token.text)
                and any(ch.isdigit() for ch in token.text)
                and parse_date(token.text) is None
            ):
                return _candidate(match, token.text, token.text, [token], rule, [])
    return None


def _money_in(
    match: LabelMatch, tokens: Sequence[Token], rule: str, settings: Settings
) -> Candidate | None:
    """The amount for a money label. Amounts printed with decimals are preferred over whole
    numbers on the same stretch of line: money is almost always printed with decimals, and in
    E18 a misread rate ("23%" read as "234") was taken as the tax. Whole numbers are used only
    when nothing else is there, and they carry the note `no_decimal_separator`."""
    currency, rate, rate_tokens = None, None, []
    amounts = []
    if _whole_units(settings):
        tokens = _join_thousands(tokens)
    elif languages.LANGUAGE.get() == "fr":
        tokens = _join_spaced(tokens)
    for token in tokens:
        word = normalize(token.text)
        if word in CURRENCY_WORDS:
            currency = CURRENCY_WORDS[word]
            continue
        if word in FILLERS or not word:
            continue
        if m := RATE.fullmatch(token.text):
            rate = Decimal(m[1].replace(",", "."))
            rate_tokens.append(token)
            continue
        parsed = parse_amount(token.text, decimal_hint=settings.decimal_hint)
        if parsed is not None:
            amounts.append((token, parsed))
    if not amounts:
        return None
    with_decimals = [a for a in amounts if "no_decimal_separator" not in a[1].notes]
    token, parsed = (with_decimals or amounts)[0]
    if match.field == "tax" and languages.LANGUAGE.get() is not None:
        after_base = _tax_not_its_base(with_decimals, rate)
        if after_base is None and match.phrase in languages.TAX_BASE:
            return None
        token, parsed = after_base or (token, parsed)
    notes = list(parsed.notes)
    parts = getattr(token, "parts", None)
    if parts:  # "20" "000" read as one amount (_join_thousands)
        notes.append("thousands_joined")
    if parsed.ambiguous:
        notes.append("ambiguous_amount")
    return _candidate(
        match,
        parsed.value,
        token.text,
        list(parts) if parts else [token],
        rule,
        notes,
        rate=rate,
        rate_tokens=rate_tokens,
        currency=parsed.currency or currency,
    )


def _tax_not_its_base(amounts: list, rate: Decimal | None):
    """ "USt. 19% 198,00 37,62" and "TVA 20,0% 81,90 16,38" print the taxed amount, then the tax:
    the second amount, when it is the rate times the first (to a cent)."""
    if rate is None or len(amounts) < 2:
        return None
    base, tax = amounts[0][1].value, amounts[1][1].value
    return amounts[1] if abs(base * rate / 100 - tax) <= Decimal("0.01") else None


def _whole_units(settings: Settings) -> bool:
    from documind.normalize.amounts import AMOUNT_LOCALE, WHOLE

    return (settings.decimal_hint or AMOUNT_LOCALE.get()) == WHOLE


@dataclass(frozen=True)
class _Joined:
    """Words read as one amount: "20" "000" is 20.000 when the currency has no cents."""

    text: str
    box: object
    parts: tuple[Token, ...]


SPACED_END = re.compile(r"\d{3},\d{2}")


def _join_spaced(tokens: Sequence[Token]) -> list:
    """French groups thousands with a space: "1", "980,00" is 1980,00. Joined when the words sit
    within half a character height; read apart, the amount would lose its thousands."""
    out: list = []
    run: list[Token] = []
    for t in tokens:
        near = bool(run) and 0 <= t.box.x0 - run[-1].box.x1 <= 0.5 * t.box.height
        if near and SPACED_END.fullmatch(t.text):
            box = run[0].box.union(t.box)
            out.append(_Joined("".join(x.text for x in (*run, t)), box, (*run, t)))
            run = []
        elif near and THOUSANDS_GROUP.fullmatch(t.text):
            run.append(t)
        else:
            out += run
            run = [t] if LEAD_GROUP.fullmatch(t.text) else []
            if not run:
                out.append(t)
    return out + run


THOUSANDS_GROUP = re.compile(r"\d{3}")
LEAD_GROUP = re.compile(r"\d{1,3}")


def _join_thousands(tokens: Sequence[Token]) -> list:
    """In a currency with no cents, OCR often splits "20.000" at its separator into "20" and
    "000". Neighbouring words, the first 1-3 digits and each next exactly 3, closer than 1.5
    character heights, become one amount noted `thousands_joined`: an interpretation, used only
    when a rule confirms it (extraction.extract, `_review`)."""
    out, i = [], 0
    while i < len(tokens):
        t = tokens[i]
        run = [t]
        if LEAD_GROUP.fullmatch(t.text):
            while i + len(run) < len(tokens):
                nxt, last = tokens[i + len(run)], run[-1]
                gap = nxt.box.x0 - last.box.x1
                if not THOUSANDS_GROUP.fullmatch(nxt.text) or not 0 <= gap <= 1.5 * max(
                    last.box.height, nxt.box.height
                ):
                    break
                run.append(nxt)
        if len(run) > 1:
            box = run[0].box.union(run[-1].box)
            out.append(_Joined(".".join(x.text for x in run), box, tuple(run)))
        else:
            out.append(t)
        i += len(run)
    return out


def _candidate(
    match: LabelMatch,
    value,
    raw: str,
    tokens: list[Token],
    rule: str,
    notes: list[str],
    *,
    rate=None,
    rate_tokens=(),
    currency=None,
    readings=(),
) -> Candidate:
    # The printed rate ("9%") is evidence too: the review page boxes it with the label.
    evidence = (
        tuple(Evidence.of("value", t) for t in tokens)
        + tuple(Evidence.of("label", t) for t in match.tokens)
        + tuple(Evidence.of("rate", t) for t in rate_tokens)
    )
    return Candidate(
        field=match.field,
        value=value,
        raw_text=raw,
        evidence=evidence,
        rule=rule,
        label=match.phrase,
        strength=match.strength,
        notes=tuple(notes) + (("label_read_approximately",) if match.approximate else ()),
        readings=tuple(readings),
        rate=rate,
        tax_included=match.tax_included,
        currency=currency,
    )
