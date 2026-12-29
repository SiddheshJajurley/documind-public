"""Ask the LLM for field values, constrained to what the page shows (Stage 3.4).

1. The page's OCR text, one text line per line, top to bottom.
2. A JSON Schema built **for this page**: each amount field may only be one of the amounts read on
   the page (or null), each date one of the dates read, the document number one of the
   number-like words, the currency one of the currency codes printed. The model can choose
   wrongly, but cannot invent a value (grounding by construction). Only the supplier name is
   free text, and it must still be found on the page afterwards (`extraction.linker`).
3. Temperature 0, thinking off, a short answer.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from documind.extraction.tokens import Line
from documind.llm.client import LlmClient
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date

MONEY = ("subtotal", "tax", "total", "amount_paid")
DATES = ("date", "due_date")
FIELDS = ("supplier_name", "document_number", "date", "due_date", "currency", *MONEY)
CURRENCIES = ("EUR", "USD", "GBP", "INR", "CHF", "JPY", "CNY", "AUD", "CAD", "SGD", "AED")
MAX_SPAN = 3

SYSTEM = (
    "You read the OCR text of one invoice or receipt and return its header fields as JSON. "
    "Choose each value exactly as it applies to this document; use null when the field is not "
    "printed. total is the final amount to pay; subtotal is before tax; tax is the tax amount; "
    "amount_paid only if a payment is printed; due_date only if a payment due date is printed; "
    "document_number is the invoice or receipt number (not an order, account or phone number); "
    "supplier_name is the business that issued the document."
)


@dataclass(frozen=True)
class Proposal:
    values: dict[str, object]  # field -> Decimal | date | str | None
    seconds: float
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    options: dict[str, int]  # how many choices each constrained field had


def page_text(lines: Sequence[Line]) -> str:
    return "\n".join(" ".join(t.text for t in line.tokens) for line in lines)


def _spans(lines: Sequence[Line]):
    for line in lines:
        words = [t.text for t in line.tokens]
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + MAX_SPAN) + 1):
                yield " ".join(words[start:end])


def _has_digit(text: str) -> bool:
    return any(c.isdigit() for c in text)


def choices(lines: Sequence[Line]) -> dict[str, list[str]]:
    """Every amount, date, number-like word and currency code readable on the page."""
    dates: set[str] = set()
    for span in _spans(lines):
        if (d := parse_date(span)) is not None:
            dates.update(r.isoformat() for r in d.readings)
    words = [t.text.strip(":;") for line in lines for t in line.tokens]
    amounts = {
        f"{a.value:.2f}"
        for w in words
        if (a := parse_amount(w)) is not None and a.value >= 0 and _has_digit(w)
    }
    ids = {
        w.strip(".,")
        for w in words
        if _has_digit(w)
        and len(w.strip(".,")) >= 3
        and "%" not in w  # "20%" was chosen as a document number (E06)
        and not re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", w)  # a time
        and parse_amount(w) is None
        and parse_date(w) is None
    }
    words = {w.strip(".,()").upper() for w in words}
    return {
        "amounts": sorted(amounts, key=Decimal),
        "dates": sorted(dates),
        "ids": sorted(ids),
        "currencies": [c for c in CURRENCIES if c in words],
    }


def schema(options: dict[str, list[str]]) -> dict:
    def one_of(values: list[str]) -> dict:
        return {"enum": [*values, None]}

    properties: dict = {"supplier_name": {"type": ["string", "null"], "maxLength": 80}}
    properties["document_number"] = one_of(options["ids"])
    properties |= {name: one_of(options["dates"]) for name in DATES}
    properties["currency"] = one_of(options["currencies"])
    # Amounts as JSON *numbers*. Offered as strings ("4,933.18"), every model answered null for
    # every amount in E06: a model writes an amount as a bare number, and the grammar allowed
    # only a quote or null, so null won. As numbers, the 2B model chose them right.
    numbers = [float(a) for a in options["amounts"]]
    properties |= {name: {"enum": [*numbers, None]} for name in MONEY}
    return {
        "type": "object",
        "properties": properties,
        "required": list(FIELDS),
        "additionalProperties": False,
    }


def _typed(name: str, value: object) -> object:
    if value is None or value == "":
        return None
    if name in MONEY:  # a JSON number read as Decimal by the client, to the cent
        return Decimal(str(value)).quantize(Decimal("0.01"))
    if name in DATES:
        return dt.date.fromisoformat(str(value))
    return str(value).strip() or None


def propose(lines: Sequence[Line], client: LlmClient) -> Proposal:
    options = choices(lines)
    answer = client.complete_json(SYSTEM, page_text(lines), schema(options))
    values = {name: _typed(name, answer.data.get(name)) for name in FIELDS}
    return Proposal(
        values,
        round(answer.seconds, 2),
        answer.model,
        answer.prompt_tokens,
        answer.completion_tokens,
        {k: len(v) for k, v in options.items()},
    )
