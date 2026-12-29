"""Human review: what a reviewer may change, and what the rules say about it (Stage 4.1,
docs/PHASE4_DESIGN.md). Pure functions; the API (`api/app.py`) stores the results.

- The machine's result is never changed. The reviewer's values live next to it
  (`extractions.reviewed`: field -> {value, state, by, at, note}); the **effective** value of a
  field is the reviewer's if there is one, else the machine's.
- `parse_value`: a typed check of what the reviewer typed (money as a decimal, ISO dates, a
  three-letter currency, non-empty text). Clearing a value is allowed.
- `recheck`: the validation rules again, on the effective values, so the reviewer sees
  "subtotal + tax = total" pass once the digit is fixed.
- `approval_blockers`: what stops an approval: a required field without a value, or a failed rule
  the reviewer has not explicitly overridden (with a note), or a pen mark nobody checked
  (`unchecked_marks`, ADR-0081).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

from documind.extraction.model import Candidate, Field, LineItem, Status
from documind.normalize.amounts import parse_amount
from documind.schemas import (
    ALL_FIELDS,
    DATE_FIELDS,
    MONEY_FIELDS,
    QUANTITY_FIELDS,
    REQUIRED_BY_KIND,
)
from documind.validation.rules import REQUIRED, validate


def kind_of(result: dict) -> str | None:
    return (result.get("document_type") or {}).get("kind")


def required_for(result: dict) -> tuple[str, ...]:
    return REQUIRED_BY_KIND.get(kind_of(result) or "", REQUIRED)


class ReviewError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code, self.detail = code, detail


def same_number(a: str | None, b: str | None) -> bool:
    """Do two stored numbers mean the same value ("370" and "370.00")? Text that is not a
    number is never the same (audit F-07)."""
    if a is None or b is None:
        return False
    try:
        return Decimal(a) == Decimal(b)
    except InvalidOperation:
        return False


def parse_value(field: str, raw: str | None) -> str | None:
    """The reviewer's text as the canonical stored string, or None to clear the field."""
    if field not in ALL_FIELDS:
        raise ReviewError("unknown_field", f"no field {field!r}")
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    if field in MONEY_FIELDS:
        amount = parse_amount(text, ".")
        if amount is None or amount.value < 0:
            raise ReviewError("invalid_amount", f"{text!r} is not an amount (e.g. 1234.56)")
        return f"{amount.value:.2f}"
    if field in QUANTITY_FIELDS:
        if not re.fullmatch(r"\d{1,6}", text):
            raise ReviewError("invalid_quantity", f"{text!r} is not a whole number (e.g. 12)")
        return str(int(text))
    if field in DATE_FIELDS:
        try:
            return dt.date.fromisoformat(text).isoformat()
        except ValueError as e:
            raise ReviewError("invalid_date", f"{text!r} is not a date (YYYY-MM-DD)") from e
    if field == "currency":
        if not re.fullmatch(r"[A-Za-z]{3}", text):
            raise ReviewError("invalid_currency", f"{text!r} is not a currency code (e.g. EUR)")
        return text.upper()
    if len(text) > 200:
        raise ReviewError("too_long", "at most 200 characters")
    return text


def effective(result: dict, reviewed: dict) -> dict[str, str | None]:
    return {
        name: reviewed[name]["value"] if name in reviewed else f["value"]
        for name, f in result["fields"].items()
    }


def _typed(name: str, value: str | None):
    if value is None:
        return None
    if name in MONEY_FIELDS or name in QUANTITY_FIELDS:
        return Decimal(value)
    if name in DATE_FIELDS:
        return dt.date.fromisoformat(value)
    return value


def recheck(
    result: dict,
    values: dict[str, str | None],
    today: dt.date | None = None,
    items: list[dict] | None = None,
) -> list[dict]:
    """The validation rules on the effective values (printed tax rate and payment terms as the
    machine read them). `items`: the effective line items (`verification.items.rule_rows`);
    by default the machine's."""
    tax = result["fields"]["tax"]
    candidates = ()
    if tax.get("rate"):
        candidates = (
            Candidate(
                "tax", None, "", (), "review", "tax", 1,
                rate=Decimal(tax["rate"]), tax_included=bool(result.get("tax_included")),
            ),
        )  # fmt: skip
    elif result.get("tax_included"):
        candidates = (Candidate("tax", None, "", (), "review", "tax", 1, tax_included=True),)
    fields = {}
    for name in values:
        value = _typed(name, values[name])
        status = Status.EXTRACTED if value is not None else Status.MISSING
        fields[name] = Field(name, value, status, candidates=candidates if name == "tax" else ())
    items = [
        LineItem(
            i["line"],
            i["description"],
            Decimal(i["amount"]) if i["amount"] is not None else None,
            Decimal(i["quantity"]) if i["quantity"] is not None else None,
            Decimal(i["unit_price"]) if i["unit_price"] is not None else None,
        )
        for i in (result.get("line_items", []) if items is None else items)
    ]
    net = next(
        (
            int(m[1])
            for r in result.get("validation", [])
            if r["rule"] == "R-DATE-003" and (m := re.search(r"Net (\d+)", r["message"]))
        ),
        None,
    )
    today = today or dt.date.today()
    # The same arithmetic as at extraction (audit F-04): its tolerance, and the service charges
    # and discounts printed on the page (stored since schema 1.3.0; none before).
    tolerance = Decimal(str((result.get("settings") or {}).get("tolerance") or "0"))
    adjustments = tuple((a["label"], Decimal(a["amount"])) for a in result.get("adjustments") or ())
    checks = validate(
        fields,
        items,
        today,
        tolerance,
        net,
        required_for(result),
        kind_of(result),
        adjustments,
    )
    return [
        {
            "rule": r.rule,
            "outcome": r.outcome,
            "severity": r.severity,
            "fields": list(r.fields),
            "message": r.message,
            "observed": r.observed,
            "expected": r.expected,
        }
        for r in checks
    ]


NOTES_UNCHECKED = "drawing_notes_unchecked"  # accepted by ticking it, without a note


def unchecked_marks(
    result: dict, reviewed: dict | None = None, items: Sequence[dict] = ()
) -> list[str]:
    """What was drawn on the PDF and no person has answered yet (ADR-0081). A marked value needs
    that value confirmed or corrected; a marked line-item cell needs that cell confirmed or
    corrected, or its row removed. `items`: the effective rows (`verification.items`)."""
    check = (result.get("source") or {}).get("text_layer_check") or {}
    rows = {str(r["line"]): r for r in items if r["line"] is not None}
    out = []
    for name in sorted(check.get("pen_marks") or {}):
        if not name.startswith("item:"):
            if name not in (reviewed or {}):
                out.append(f"pen_mark_unchecked:{name}")
            continue
        _, line, attribute = name.split(":")
        row = rows.get(line)
        if row is None:  # never expected; an unknown row must not hide a mark
            out.append(f"pen_mark_unchecked:{name}")
        elif not row["removed"] and (
            attribute not in row["reviewed"] or attribute in row["computed"]
        ):
            out.append(f"pen_mark_unchecked:item:{row['row']}:{attribute}")
    if check.get("drawing_notes"):
        out.append(NOTES_UNCHECKED)
    return out


def approval_blockers(
    values: dict[str, str | None],
    checks: list[dict],
    overrides: list[str],
    required: tuple[str, ...] = REQUIRED,
    open_critical: list[dict] = (),
    marks: Sequence[str] = (),
) -> list[str]:
    """`overrides` accepts failed rules only. An open critical discrepancy (ADR-0072) is closed by
    correcting the value or by resolving it with a reason, never by an override. `marks`:
    `unchecked_marks`; of these, `overrides` accepts only NOTES_UNCHECKED."""
    blockers = [f"required_field_missing:{name}" for name in required if values[name] is None]
    blockers += [
        f"rule_failed:{c['rule']}"
        for c in checks
        if c["outcome"] == "fail" and c["rule"] not in overrides and c["rule"] != "R-REQ-001"
    ]
    blockers += [f"discrepancy_unresolved:{d['id']}" for d in open_critical]
    blockers += [m for m in marks if m != NOTES_UNCHECKED or m not in overrides]
    return blockers


def export_corrections(database_url: str, out) -> int:
    """Every approved extraction as one JSON line: the machine's values, the reviewer's, the
    effective ones, and which fields a person corrected. The labels Phase 5 trains on."""
    import json
    from pathlib import Path

    from sqlalchemy import select

    from documind.storage import db
    from documind.storage.models import Document, Extraction
    from documind.verification.items import ATTRIBUTES, effective_items

    count = 0
    with db.session_scope(database_url) as session, Path(out).open("w", encoding="utf-8") as f:
        rows = session.execute(
            select(Extraction, Document)
            .join(Document, Document.id == Extraction.document_id)
            .where(Extraction.review_status == "approved")
            .order_by(Extraction.created_at)
        ).all()
        for extraction, document in rows:
            result = extraction.result
            line = {
                "extraction_id": str(extraction.id),
                "document_sha256": document.sha256,
                "schema_id": result.get("schema_id"),
                "source_path": result.get("source", {}).get("path"),
                "machine": {n: f["value"] for n, f in result["fields"].items()},
                "effective": effective(result, extraction.reviewed),
                "machine_items": [
                    {
                        k: i.get(k)
                        for k in ("line", "description", "quantity", "unit_price", "amount")
                    }
                    for i in result.get("line_items", [])
                ],
                "items": [
                    {k: r[k] for k in ("row", "line", "origin", *ATTRIBUTES)}
                    for r in effective_items(result, extraction.reviewed_items)
                    if not r["removed"]
                ],
                "corrected": sorted(
                    n for n, r in extraction.reviewed.items() if r.get("state") == "corrected"
                ),
                "confirmed": sorted(
                    n for n, r in extraction.reviewed.items() if r.get("state") == "confirmed"
                ),
            }
            f.write(json.dumps(line) + "\n")
            count += 1
    return count
