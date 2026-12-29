"""Field metrics (proposal I.2): type-aware equality, then TP / FP / FN / TN per document and field.

**Outcomes:**
- TP: the prediction is non-null and equals the gold;
- FP: the prediction is non-null and (the gold is null, or they differ);
- FN: the gold is non-null and (the prediction is null, or they differ);
- TN: both are null.
A wrong value is therefore both an FP and an FN: it is punished more than a missing one.

**Comparators** (versioned: changing one changes the numbers):
- money: Decimal equality to the cent;
- date: ISO equality;
- id: NFKC, uppercase, whitespace removed;
- text: whitespace collapsed, case-folded. ANLS is reported alongside: 1 - normalized
  Levenshtein distance, set to 0 below 0.5;
- quantity: whole-number equality ("1,203" = "1203").

fields-v1 (bench-v1, Stage 6.3) adds the credit and delivery note fields; the comparators of the
fields-v0 fields are unchanged.

Values arrive as the JSON output writes them (strings, or null), and so does the gold.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from documind.text.align import levenshtein

COMPARATOR_VERSION = "fields-v1"
FIELD_TYPES = {
    "supplier_name": "text",
    "document_number": "id",
    "date": "date",
    "due_date": "date",
    "currency": "id",
    "subtotal": "money",
    "tax": "money",
    "total": "money",
    "amount_paid": "money",
    "original_invoice_number": "id",
    "order_reference": "id",
    "delivery_address": "text",
    "total_quantity": "quantity",
}


def canonical(kind: str, value: object) -> str | None:
    if value is None:
        return None
    text = str(value)
    if kind == "money":
        try:
            return str(Decimal(text.replace(",", "")).quantize(Decimal("0.01")))
        except InvalidOperation:
            return f"unparsable:{text}"
    if kind == "date":
        return text[:10]
    if kind == "quantity":
        try:
            return str(Decimal(text.replace(",", "")).normalize())
        except InvalidOperation:
            return f"unparsable:{text}"
    if kind == "id":
        return "".join(unicodedata.normalize("NFKC", text).upper().split())
    return " ".join(text.split()).casefold()


def anls(prediction: str | None, gold: str | None) -> float:
    if prediction is None or gold is None:
        return float(prediction == gold)
    a, b = " ".join(prediction.split()).casefold(), " ".join(gold.split()).casefold()
    if not a and not b:
        return 1.0
    similarity = 1 - levenshtein(a, b) / max(len(a), len(b))
    return similarity if similarity >= 0.5 else 0.0


@dataclass(frozen=True)
class Outcome:
    field: str
    tp: int
    fp: int
    fn: int
    tn: int
    prediction: str | None
    gold: str | None

    @property
    def wrong(self) -> bool:
        """A value was claimed and it is not the gold (the dangerous outcome)."""
        return self.fp == 1


def score_field(name: str, prediction: object, gold: object, spaces: bool = True) -> Outcome:
    """`spaces=False`: the gold writes words without their spaces (WildReceipt's
    "KOREANRESTAURANT"), so text fields are compared with spaces removed."""
    kind = FIELD_TYPES[name]
    p, g = canonical(kind, prediction), canonical(kind, gold)
    if not spaces and kind == "text":
        p, g = (None if v is None else v.replace(" ", "") for v in (p, g))
    raw_p = None if prediction is None else str(prediction)
    raw_g = None if gold is None else str(gold)
    if p is None and g is None:
        return Outcome(name, 0, 0, 0, 1, raw_p, raw_g)
    if p is None:
        return Outcome(name, 0, 0, 1, 0, raw_p, raw_g)
    if g is None:
        return Outcome(name, 0, 1, 0, 0, raw_p, raw_g)
    if p == g:
        return Outcome(name, 1, 0, 0, 0, raw_p, raw_g)
    return Outcome(name, 0, 1, 1, 0, raw_p, raw_g)


@dataclass(frozen=True)
class PRF:
    tp: int
    fp: int
    fn: int
    tn: int

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        if p is None or r is None:
            return None
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def wrong_value_rate(self) -> float | None:
        """Wrong values among non-null predictions."""
        claimed = self.tp + self.fp
        return self.fp / claimed if claimed else None


def pool(outcomes: Iterable[Outcome]) -> PRF:
    tp = fp = fn = tn = 0
    for o in outcomes:
        tp, fp, fn, tn = tp + o.tp, fp + o.fp, fn + o.fn, tn + o.tn
    return PRF(tp, fp, fn, tn)
