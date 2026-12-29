"""The extraction contract for this slice: fields with status, evidence and candidates.

A field is in exactly one status (proposal E.2):
- `extracted`: read from the page, at a labelled position;
- `inferred`: computed by a named rule from other extracted values (for example total tax =
  CGST + SGST). Never auto-accepted in version 1 (decision M-7);
- `missing`: searched for, not found; value None;
- `conflict`: different readings and no rule to choose; value None, readings in `candidates`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from documind.domain.geometry import BBox

Value = Decimal | dt.date | str


class Status(StrEnum):
    EXTRACTED = "extracted"
    INFERRED = "inferred"
    MISSING = "missing"
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class Evidence:
    role: str  # "value" or "label"
    text: str
    box: BBox  # page pixels
    agreement: float  # OCR agreement of this token (1.0 for a text layer)
    method: str
    # Reading facts for the confidence model only, never in the JSON output (ADR-0062).
    seen_agreement: float = 1.0
    engine: str = ""

    @classmethod
    def of(cls, role: str, token) -> Evidence:
        """Evidence that this page word (an extraction.tokens.Token) plays `role`."""
        return cls(
            role, token.text, token.box, token.agreement, token.method,
            token.seen_agreement, token.engine,
        )  # fmt: skip


@dataclass(frozen=True)
class Candidate:
    field: str
    value: Value | None  # None for an ambiguous reading (see `readings`)
    raw_text: str
    evidence: tuple[Evidence, ...]
    rule: str  # how it was found: "right_of_label" or "below_label"
    label: str  # the label phrase, e.g. "grand total"
    strength: int  # label strength within its field (higher is stronger)
    notes: tuple[str, ...] = ()
    readings: tuple[Value, ...] = ()  # every valid reading when ambiguous (dates)
    rate: Decimal | None = None  # a printed tax rate on the same line
    tax_included: bool = False
    currency: str | None = None  # a currency printed next to the value


@dataclass(frozen=True)
class Field:
    name: str
    value: Value | None
    status: Status
    raw_text: str | None = None
    evidence: tuple[Evidence, ...] = ()
    candidates: tuple[Candidate, ...] = ()
    resolution: str = ""  # which rule decided between candidates, if any
    notes: tuple[str, ...] = ()
    derived_from: tuple[str, ...] = ()  # for inferred values
    review_reasons: tuple[str, ...] = ()
    confirmed_by: tuple[str, ...] = ()  # passing validation rules that involve this field
    # Calibrated probability that the value is right (docs/CALIBRATION_DESIGN.md); None when
    # there is no value or no calibrator has been built.
    confidence: float | None = None

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons)


@dataclass(frozen=True)
class LineItem:
    line_index: int
    description: str
    amount: Decimal | None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    evidence: tuple[Evidence, ...] = field(default=())
    notes: tuple[str, ...] = ()  # row checks, see extraction.line_items
    quantity_inferred: bool = False  # computed as amount / unit price, not read


@dataclass(frozen=True)
class RereadRow:
    """One item row's amount cell, re-read from the image (docs/ITEM_REREAD_DESIGN.md)."""

    line_index: int
    original: str | None  # the full-page reading of the cell, None when nothing was there
    readings: tuple[str, ...]  # each re-read's raw text
    vote: Decimal | None
    used: Decimal | None = None  # the value put into the extraction, if this row changed


@dataclass(frozen=True)
class ItemReread:
    """What re-reading the amount column did. `outcome` is one of: primaries_sum (the readings
    as voted add up), chosen_by_sum (exactly one choice of at most 2 alternatives adds up),
    no_fit, ambiguous, subtotal_unconfirmed, rejected_by_checks."""

    outcome: str
    rows: tuple[RereadRow, ...]
    target: Decimal | None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    rule: str
    outcome: str  # pass | fail | unable_to_evaluate | not_applicable
    severity: str  # error | warning
    fields: tuple[str, ...]
    message: str
    observed: str | None = None
    expected: str | None = None
