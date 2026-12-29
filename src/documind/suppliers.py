"""Supplier memory (ADR-0064, ADR-0026's option C; docs/OCR_IDENTIFIERS_DESIGN.md).

What a person has confirmed about each supplier: its name as approved in review (or read from
an exact text layer), and its document numbers. It is learned only from confirmed documents,
never from unreviewed OCR, so a misreading cannot teach itself.

After extraction, `apply_memory` uses it three ways:
- **R-SUP-001, a known supplier:** an OCR'd supplier name that both readers agree on and that
  exactly matches a confirmed supplier (after normalising case, spaces and punctuation) counts
  as confirmed. Its `uncertain_ocr` and `low_field_confidence` are lifted: a person already
  confirmed that exact name. A new name, a misread or a wrong line still goes to review, so
  each supplier's first document always does.
- **`possible_duplicate`:** the same supplier and document number were already confirmed.
- **`number_shape_unusual`:** the supplier has at least `SHAPE_MIN` confirmed numbers, all of
  one shape (digits as 9, letters as A: "INV-9999-9999"), and this number has another shape.

Numbers are remembered **per document type**: a supplier's credit notes ("CN-2023-3800") and
invoices ("INV-2026-5857") are separate series. Mixing them sent a correct credit note to
review as `number_shape_unusual` on bench-v1 dev (crn-pdf-44004-plain).

Stores: `InMemorySuppliers` (CLI, harness, tests) and, for the worker, one built from the
database's approved extractions (`storage.db.supplier_memory`).
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from documind.extraction.extract import Decision, Extraction
from documind.extraction.identifiers import readers_agree

KNOWN = "R-SUP-001"
LIFTED = frozenset({"uncertain_ocr", "low_field_confidence"})
DUPLICATE = "possible_duplicate"
SHAPE = "number_shape_unusual"
SHAPE_MIN = 5  # confirmed numbers, all of one shape, before a different shape is questioned


def supplier_key(name: str | None) -> str | None:
    """Case, accents' compatibility forms, punctuation and spacing do not matter:
    "Morton-Leach, Ltd." and "MORTON LEACH LTD" are the same supplier."""
    if not name:
        return None
    text = unicodedata.normalize("NFKC", name).casefold()
    words = re.findall(r"\w+", text)
    return " ".join(words) or None


def number_key(number: str | None) -> str | None:
    return re.sub(r"\s+", "", number).casefold() if number else None


def number_shape(number: str) -> str:
    return "".join("9" if ch.isdigit() else "A" if ch.isalpha() else ch for ch in number)


class SupplierMemory(Protocol):
    def known(self, key: str) -> bool: ...

    def numbers(self, key: str, kind: str | None = None) -> Sequence[str]: ...


class InMemorySuppliers:
    def __init__(self) -> None:
        self._suppliers: set[str] = set()
        self._numbers: dict[tuple[str, str | None], list[str]] = defaultdict(list)

    def confirm(
        self, supplier: str | None, number: str | None = None, kind: str | None = None
    ) -> None:
        """A person confirmed this supplier name (and number, on a document of this kind)."""
        key = supplier_key(supplier)
        if key is None:
            return
        self._suppliers.add(key)
        if number:
            self._numbers[(key, kind)].append(number)

    def known(self, key: str) -> bool:
        return key in self._suppliers

    def numbers(self, key: str, kind: str | None = None) -> Sequence[str]:
        """The supplier's confirmed numbers on documents of this kind."""
        return tuple(self._numbers.get((key, kind), ()))

    def __len__(self) -> int:
        return len(self._suppliers)


def kind_of(x: Extraction) -> str | None:
    return x.document_type.kind if x.document_type is not None else None


def _read_by_ocr(evidence) -> bool:
    return any(e.role == "value" and e.method != "text_layer" for e in evidence)


def apply_memory(x: Extraction, memory: SupplierMemory | None) -> Extraction:
    """`x` with what the supplier memory confirms or questions; the decision follows. A retake
    stays a retake; page-level reasons stay as they were."""
    if memory is None or "supplier_name" not in x.fields:
        return x
    fields = dict(x.fields)
    removed: list[str] = []
    added: list[str] = []
    supplier = fields["supplier_name"]
    key = supplier_key(supplier.value if isinstance(supplier.value, str) else None)
    if key is not None and memory.known(key):
        if _read_by_ocr(supplier.evidence) and readers_agree(supplier.evidence):
            lift = [r for r in supplier.review_reasons if r in LIFTED]
            removed += [f"supplier_name:{r}" for r in lift]
            fields["supplier_name"] = replace(
                supplier,
                review_reasons=tuple(r for r in supplier.review_reasons if r not in LIFTED),
                confirmed_by=(*supplier.confirmed_by, KNOWN),
            )
        number = fields.get("document_number")
        value = number.value if number is not None and isinstance(number.value, str) else None
        if value:
            past = memory.numbers(key, kind_of(x))
            reasons = []
            if number_key(value) in {number_key(n) for n in past}:
                reasons.append(DUPLICATE)
            shapes = {number_shape(n) for n in past}
            if len(past) >= SHAPE_MIN and len(shapes) == 1 and number_shape(value) not in shapes:
                reasons.append(SHAPE)
            if reasons:
                added += [f"document_number:{r}" for r in reasons]
                fields["document_number"] = replace(
                    number, review_reasons=(*number.review_reasons, *reasons)
                )
    if not removed and not added:
        return replace(x, fields=fields)
    decision = x.decision
    if decision.action in ("accept", "human_review"):
        reasons = [r for r in decision.reasons if r not in removed] + added
        reasons = list(dict.fromkeys(reasons))
        decision = Decision("human_review" if reasons else "accept", tuple(reasons))
    return replace(x, fields=fields, decision=decision)
