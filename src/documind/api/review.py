"""Reviewing: correct, confirm, resolve, approve and reject (Stage 4.1, ADR-0072).

Optimistic locking: every write names the `version` it was based on; if the extraction changed
since, it is refused with 409 and nothing is lost. Every write leaves an audit event."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update

from documind import review as rv
from documind.api.common import Api, Problem
from documind.storage import db
from documind.storage.models import Extraction, ReviewEvent
from documind.verification import discrepancies as vd
from documind.verification import edits as ve


class FieldEdit(BaseModel):
    expected_version: int
    # Development only (DOCUMIND_AUTH=off): who reviews. With accounts, the signed-in user.
    reviewer: str | None = Field(default=None, max_length=100)
    value: str | None = None
    confirm: bool = False  # keep the machine's value, marked as checked by a person
    note: str | None = Field(default=None, max_length=2000)


class ItemEdit(BaseModel):
    """Only the keys sent change; `null` clears a value. `confirm`: true for every attribute the
    machine read, or a list of attributes. `removed`: true removes the row (a note is required),
    false restores it."""

    model_config = ConfigDict(extra="forbid")
    expected_version: int
    reviewer: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    quantity: str | None = Field(default=None, max_length=40)
    unit_price: str | None = Field(default=None, max_length=40)
    amount: str | None = Field(default=None, max_length=40)
    tax_rate: str | None = Field(default=None, max_length=40)
    confirm: bool | list[str] = False
    removed: bool | None = None
    note: str | None = Field(default=None, max_length=2000)


class ItemAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int
    reviewer: str | None = Field(default=None, max_length=100)
    after: str | None = Field(default=None, max_length=16)  # the row to add after; null: first
    description: str = Field(max_length=1000)
    quantity: str | None = Field(default=None, max_length=40)
    unit_price: str | None = Field(default=None, max_length=40)
    amount: str | None = Field(default=None, max_length=40)
    tax_rate: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=2000)


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int
    reviewer: str | None = Field(default=None, max_length=100)
    resolution: Literal["value_is_correct", "not_applicable"]
    note: str | None = Field(default=None, max_length=2000)


class Decision(BaseModel):
    expected_version: int
    reviewer: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=2000)
    # Failed rules the reviewer accepts anyway (needs a note), and "drawing_notes_unchecked": the
    # reviewer has looked at the notes drawn on the page (no note needed, ADR-0081).
    overrides: list[str] = []


def _item_event(e: ve.ItemEvent, reviewer: str) -> dict:
    return {
        "reviewer": reviewer,
        "action": e.action,
        "field": e.field,
        "old_value": e.old_value,
        "new_value": e.new_value,
        "machine_value": e.machine_value,
        "note": e.note,
    }


def _resolution_event(d: dict, reviewer: str, kind: str, note: str | None) -> dict:
    return {
        "reviewer": reviewer,
        "action": "resolve_discrepancy",
        "field": d["id"],
        "old_value": d["value"],
        "new_value": kind,
        "machine_value": d["machine_value"],
        "note": note,
    }


def routes(api: Api) -> APIRouter:
    routes = APIRouter()
    config = api.config
    reviewer_of = api.reviewer_of
    get_extraction = api.get_extraction

    def _for_review(session, extraction_id: uuid.UUID, expected_version: int) -> Extraction:
        extraction = session.get(Extraction, extraction_id, with_for_update=True)
        if extraction is None:
            raise Problem(404, "not_found", "No such extraction")
        if extraction.status != "succeeded" or extraction.result is None:
            raise Problem(409, "not_reviewable", "Only a finished extraction can be reviewed")
        if extraction.review_status in ("approved", "rejected"):
            raise Problem(409, "already_decided", f"Already {extraction.review_status}")
        if extraction.version != expected_version:
            raise Problem(
                409,
                "version_conflict",
                "Changed since you loaded it: reload and try again",
                f"current version {extraction.version}, yours {expected_version}",
            )
        return extraction

    def _write(session, extraction: Extraction, event: dict | list[dict], **values) -> None:
        """Bump the version only if nobody else did meanwhile (the row is also locked). The
        event records the version this write produced. Taken before the UPDATE: the UPDATE
        also refreshes `extraction.version` in the session, so reading it after gave one more."""
        produced = extraction.version + 1
        done = session.execute(
            update(Extraction)
            .where(Extraction.id == extraction.id, Extraction.version == extraction.version)
            .values(version=produced, **values)
        ).rowcount
        if not done:
            raise Problem(409, "version_conflict", "Changed since you loaded it: reload")
        for e in [event] if isinstance(event, dict) else event:
            session.add(ReviewEvent(extraction_id=extraction.id, version=produced, **e))

    def _verify(extraction: Extraction) -> vd.Verification:
        return vd.verify(
            extraction.result,
            extraction.reviewed,
            extraction.reviewed_items,
            extraction.resolved_discrepancies,
        )

    def _keep(
        extraction: Extraction, kept: list[dict], reviewer: str, at: str, note: str | None
    ) -> tuple[dict, list[dict]]:
        """A person confirmed values that open critical discrepancies doubt: one action keeps
        them, and it needs a reason (ADR-0072). Returns the new resolutions and their events."""
        if kept and not (note or "").strip():
            ids = ", ".join(d["id"] for d in kept)
            raise Problem(422, "note_required", "Keeping a doubted value needs a note (why)", ids)
        resolved = dict(extraction.resolved_discrepancies or {})
        events = []
        for d in kept:
            resolved[d["id"]] = {
                "basis": d["basis"], "kind": "value_is_correct", "by": reviewer, "at": at,
                "note": note,
            }  # fmt: skip
            events.append(_resolution_event(d, reviewer, "value_is_correct", note))
        return resolved, events

    @routes.patch("/v1/extractions/{extraction_id}/fields/{name}")
    def edit_field(request: Request, extraction_id: uuid.UUID, name: str, edit: FieldEdit) -> dict:
        reviewer = reviewer_of(request, edit.reviewer)
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, edit.expected_version)
            if name not in extraction.result["fields"]:
                raise Problem(422, "unknown_field", "Invalid value", f"no field {name!r} here")
            machine = extraction.result["fields"][name]["value"]
            try:
                value = machine if edit.confirm else rv.parse_value(name, edit.value)
            except rv.ReviewError as e:
                raise Problem(422, e.code, "Invalid value", e.detail) from e
            if (
                name in (*rv.MONEY_FIELDS, *rv.QUANTITY_FIELDS)
                and value != machine
                and rv.same_number(value, machine)
            ):
                # Typing the machine's own number ("370" -> "370.00") is confirming it: a
                # critical doubt about it then needs its reason, as a confirmation does (F-07).
                value = machine
            old = rv.effective(extraction.result, extraction.reviewed)[name]
            state = "confirmed" if value == machine else "corrected"
            at = dt.datetime.now(dt.UTC).isoformat()
            doubted = [
                d
                for d in _verify(extraction).open_critical
                if d["target"]["kind"] == "field" and d["target"]["field"] == name
            ]
            kept = doubted if state == "confirmed" and value == old else []
            resolved, resolutions = _keep(extraction, kept, reviewer, at, edit.note)
            reviewed = dict(extraction.reviewed) | {
                name: {"value": value, "state": state, "by": reviewer, "at": at, "note": edit.note}
            }
            _write(
                session,
                extraction,
                [
                    {
                        "reviewer": reviewer,
                        "action": "confirm_field" if state == "confirmed" else "correct_field",
                        "field": name,
                        "old_value": old,
                        "new_value": value,
                        "machine_value": machine,
                        "note": edit.note,
                    },
                    *resolutions,
                ],
                reviewed=reviewed,
                resolved_discrepancies=resolved,
                review_status="pending",
            )
        return get_extraction(extraction_id)

    @routes.post("/v1/extractions/{extraction_id}/approve")
    def approve(request: Request, extraction_id: uuid.UUID, decision: Decision) -> dict:
        reviewer = reviewer_of(request, decision.reviewer)
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, decision.expected_version)
            rules = [o for o in decision.overrides if o != rv.NOTES_UNCHECKED]
            if rules and not (decision.note or "").strip():
                raise Problem(422, "note_required", "Overriding a failed rule needs a note")
            # Computed again here, inside the locked transaction: what the page showed does not
            # matter, only what is stored now (ADR-0072).
            v = _verify(extraction)
            blockers = rv.approval_blockers(
                v.values,
                v.checks,
                decision.overrides,
                rv.required_for(extraction.result),
                v.open_critical,
                rv.unchecked_marks(extraction.result, extraction.reviewed, v.items),
            )
            if blockers:
                raise Problem(422, "cannot_approve", "Not ready to approve", "; ".join(blockers))
            _write(
                session,
                extraction,
                {
                    "reviewer": reviewer,
                    "action": "approve",
                    "note": decision.note,
                    "new_value": ",".join(decision.overrides) or None,
                },
                review_status="approved",
            )
        return get_extraction(extraction_id)

    @routes.patch("/v1/extractions/{extraction_id}/items/{row}")
    def edit_item(request: Request, extraction_id: uuid.UUID, row: str, edit: ItemEdit) -> dict:
        reviewer = reviewer_of(request, edit.reviewer)
        sent = edit.model_fields_set
        changes = {a: getattr(edit, a) for a in ve.ATTRIBUTES if a in sent}
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, edit.expected_version)
            confirm = edit.confirm
            if confirm is True:
                rows = {r["row"]: r for r in _verify(extraction).items}
                machine = rows.get(row, {}).get("machine", {})
                confirm = [a for a in ve.ATTRIBUTES if machine.get(a) is not None]
            at = dt.datetime.now(dt.UTC).isoformat()
            try:
                state, events = ve.edit_row(
                    extraction.result, extraction.reviewed_items, row, changes,
                    list(confirm or []), edit.removed, reviewer, at, edit.note,
                )  # fmt: skip
            except rv.ReviewError as e:
                status = 404 if e.code == "unknown_row" else 422
                raise Problem(status, e.code, "Invalid line-item edit", e.detail) from e
            confirmed = {e.field.rsplit(".", 1)[1] for e in events if e.action == "confirm_item"}
            kept = [
                d
                for d in _verify(extraction).open_critical
                if d["target"]["kind"] == "item"
                and d["target"]["row"] == row
                and d["target"]["attribute"] in confirmed
            ]
            resolved, resolutions = _keep(extraction, kept, reviewer, at, edit.note)
            _write(
                session,
                extraction,
                [*(_item_event(e, reviewer) for e in events), *resolutions],
                reviewed_items=state,
                resolved_discrepancies=resolved,
                review_status="pending",
            )
        return get_extraction(extraction_id)

    @routes.post("/v1/extractions/{extraction_id}/items", status_code=201)
    def add_item(request: Request, extraction_id: uuid.UUID, body: ItemAdd) -> dict:
        reviewer = reviewer_of(request, body.reviewer)
        values = {a: getattr(body, a) for a in ve.ATTRIBUTES if getattr(body, a) is not None}
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, body.expected_version)
            at = dt.datetime.now(dt.UTC).isoformat()
            try:
                state, row, events = ve.add_row(
                    extraction.result, extraction.reviewed_items, body.after, values,
                    reviewer, at, body.note,
                )  # fmt: skip
            except rv.ReviewError as e:
                status = 404 if e.code == "unknown_row" else 422
                raise Problem(status, e.code, "Invalid line item", e.detail) from e
            _write(
                session,
                extraction,
                [_item_event(e, reviewer) for e in events],
                reviewed_items=state,
                review_status="pending",
            )
        return get_extraction(extraction_id) | {"added_row": row}

    @routes.post("/v1/extractions/{extraction_id}/discrepancies/{discrepancy_id}/resolve")
    def resolve_discrepancy(
        request: Request, extraction_id: uuid.UUID, discrepancy_id: str, body: Resolution
    ) -> dict:
        reviewer = reviewer_of(request, body.reviewer)
        if not (body.note or "").strip():
            raise Problem(422, "note_required", "Keeping a value needs a note (why)")
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, body.expected_version)
            found = {d["id"]: d for d in _verify(extraction).discrepancies}
            if discrepancy_id not in found:
                raise Problem(
                    404, "unknown_discrepancy", "No such discrepancy on the current values",
                    discrepancy_id,
                )  # fmt: skip
            d = found[discrepancy_id]
            at = dt.datetime.now(dt.UTC).isoformat()
            resolved = dict(extraction.resolved_discrepancies or {}) | {
                d["id"]: {
                    "basis": d["basis"],
                    "kind": body.resolution,
                    "by": reviewer,
                    "at": at,
                    "note": body.note,
                }  # fmt: skip
            }
            _write(
                session,
                extraction,
                _resolution_event(d, reviewer, body.resolution, body.note),
                resolved_discrepancies=resolved,
                review_status="pending",
            )
        return get_extraction(extraction_id)

    @routes.post("/v1/extractions/{extraction_id}/reject")
    def reject(request: Request, extraction_id: uuid.UUID, decision: Decision) -> dict:
        reviewer = reviewer_of(request, decision.reviewer)
        if not (decision.note or "").strip():
            raise Problem(422, "note_required", "Rejecting needs a note (why)")
        with db.session_scope(config.database_url) as session:
            extraction = _for_review(session, extraction_id, decision.expected_version)
            _write(
                session,
                extraction,
                {"reviewer": reviewer, "action": "reject", "note": decision.note},
                review_status="rejected",
            )
        return get_extraction(extraction_id)

    return routes
