"""JSON output for an extraction: Decimal as a string ("1476.00"), dates as ISO 8601, boxes
normalized to the page (0..1), as in proposal E.2 and ADR-0013."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING

from documind.domain.geometry import BBox
from documind.extraction.model import (
    Candidate,
    Evidence,
    Field,
    ItemReread,
    LineItem,
    ValidationResult,
)

if TYPE_CHECKING:
    from documind.extraction.extract import Extraction


def extraction_to_dict(x: Extraction) -> dict:
    width, height = x.page_size

    def box(b: BBox) -> dict:
        n = b.normalized(width, height)
        return {k: round(getattr(n, k), 4) for k in ("x0", "y0", "x1", "y1")}

    def evidence(e: Evidence) -> dict:
        return {
            "role": e.role,
            "text": e.text,
            "bbox": box(e.box),
            "ocr_agreement": round(e.agreement, 3),
            "read_by": e.method,
        }

    def candidate(c: Candidate) -> dict:
        return {
            "value": _plain(c.value),
            "raw_text": c.raw_text,
            "label": c.label,
            "rule": c.rule,
            "notes": list(c.notes),
            "readings": [_plain(r) for r in c.readings],
            "evidence": [evidence(e) for e in c.evidence],
        }

    def field(f: Field) -> dict:
        return {
            "value": _plain(f.value),
            "status": f.status.value,
            "raw_text": f.raw_text,
            "evidence": [evidence(e) for e in f.evidence],
            "resolution": f.resolution or None,
            "derived_from": list(f.derived_from),
            # A rate printed with the value ("VAT 9%"), from the candidates that agree with it.
            "rate": _plain(
                next(
                    (c.rate for c in f.candidates if c.rate is not None and c.value == f.value),
                    None,
                )
            ),
            "notes": list(f.notes),
            "candidates": [candidate(c) for c in f.candidates] if len(f.candidates) > 1 else [],
            "confirmed_by": list(f.confirmed_by),
            "confidence": f.confidence,
            "review": {"required": f.needs_review, "reasons": list(f.review_reasons)},
        }

    def item(i: LineItem) -> dict:
        return {
            "line": i.line_index,
            "description": i.description,
            "quantity": _plain(i.quantity),
            "unit_price": _plain(i.unit_price),
            "amount": _plain(i.amount),
            "quantity_inferred": i.quantity_inferred,
            "notes": list(i.notes),
            "evidence": [evidence(e) for e in i.evidence],  # every word, with its role
        }

    def check(v: ValidationResult) -> dict:
        return {
            "rule": v.rule,
            "outcome": v.outcome,
            "severity": v.severity,
            "fields": list(v.fields),
            "message": v.message,
            "observed": v.observed,
            "expected": v.expected,
        }

    tax_candidates = x.fields["tax"].candidates
    return {
        "schema_id": x.schema_id,
        "document_type": x.document_type.to_dict() if x.document_type else None,
        "llm": x.llm,
        **({"tagger": x.tagger} if x.tagger is not None else {}),
        "decision": {"action": x.decision.action, "reasons": list(x.decision.reasons)},
        "fields": {name: field(f) for name, f in x.fields.items()},
        "tax_included": any(c.tax_included for c in tax_candidates) if tax_candidates else None,
        "currency": next(
            (c.currency for f in x.fields.values() for c in f.candidates if c.currency), None
        ),
        "line_items_status": x.line_items_status,
        "item_reread": _reread(x.item_reread),
        "line_items": [item(i) for i in x.line_items],
        "validation": [check(v) for v in x.validation],
        "settings": {"date_order": x.settings.date_order, "tolerance": str(x.settings.tolerance)},
        # 1.3.0 (audit F-04): only when the page prints a service charge or discount.
        **(
            {"adjustments": [{"label": a, "amount": str(v)} for a, v in x.adjustments]}
            if x.adjustments
            else {}
        ),
    }


def _plain(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _reread(r: ItemReread | None) -> dict | None:
    if r is None:
        return None
    return {
        "outcome": r.outcome,
        "target": _plain(r.target),
        "rows": [
            {
                "line": row.line_index,
                "original": row.original,
                "readings": list(row.readings),
                "vote": _plain(row.vote),
                "used": _plain(row.used),
            }
            for row in r.rows
        ],
    }
