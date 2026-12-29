"""Reading: the list with its filters, one extraction, the live stream, the overview and the
audit trail. Nothing here changes anything."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import defer as defer_column

from documind import reporting
from documind.api import live
from documind.api.common import Api, Problem, extraction_json
from documind.storage import db
from documind.storage.models import Document, Extraction, ReviewEvent

# The list filters (GET /v1/extractions?state=): one SQL condition per reporting.review_state
# value, kept in step with it by tests/integration/test_app_shell_db.py.
_E = Extraction
_OPEN = _E.review_status.is_(None)
STATE_FILTERS = {
    "processing": _E.status.in_(("queued", "running")),
    "failed": _E.status.not_in(("queued", "running", "succeeded")),
    "approved": and_(_E.status == "succeeded", _E.review_status == "approved"),
    "rejected": and_(_E.status == "succeeded", _E.review_status == "rejected"),
    "in_review": and_(_E.status == "succeeded", _E.review_status == "pending"),
    "needs_review": and_(_E.status == "succeeded", _OPEN, _E.action == "human_review"),
    "retake": and_(_E.status == "succeeded", _OPEN, _E.action == "retake_photo"),
    "accepted": and_(
        _E.status == "succeeded",
        _OPEN,
        or_(_E.action.is_(None), _E.action.not_in(("human_review", "retake_photo"))),
    ),
}
MAIN_KINDS = ("invoice", "receipt", "credit_note", "delivery_note")


def routes(api: Api) -> APIRouter:
    routes = APIRouter()
    config = api.config
    blobs = api.blobs

    @routes.get("/v1/extractions")
    def list_extractions(
        limit: int = 50,
        offset: int = 0,
        latest: bool = False,
        state: str | None = None,
        kind: str | None = None,
        q: str | None = None,
    ) -> dict:
        """Newest first. Without parameters, as before: every extraction, at most `limit`.

        latest=true: one row per document part (its latest reading), as the Documents page
        lists them. state: comma-separated reporting.review_state values. kind: invoice,
        receipt, credit_note, delivery_note or other. q: in the file name, supplier or
        document number. `total` counts every row that matches, not only this page."""
        limit, offset = max(1, min(limit, 200)), max(0, offset)
        query = _filtered(latest, state, kind, q)
        with db.session_scope(config.database_url) as session:
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.execute(
                query.add_columns(
                    Extraction.result["fields"].label("fields"),
                    Extraction.result["document_type"]["kind"].astext.label("kind"),
                    Extraction.result["decision"]["reasons"].label("reasons"),
                )
                .options(defer_column(Extraction.result), defer_column(Extraction.fingerprint))
                .order_by(Extraction.created_at.desc(), Extraction.id)
                .limit(limit)
                .offset(offset)
            ).all()
            return {
                "extractions": [
                    extraction_json(e)
                    | {
                        "original_name": d.original_name,
                        "media_type": d.media_type,
                        "kind": k,
                        "state": reporting.review_state(e.status, e.action, e.review_status),
                        "summary": reporting.summary_values(
                            {"fields": fields} if fields else None, e.reviewed
                        ),
                        "reasons": reporting.open_reasons(reasons, e.reviewed),
                    }
                    for e, d, fields, k, reasons in rows
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def _latest_ids():
        """The latest extraction of each (document, part)."""
        return (
            select(Extraction.id)
            .ext(distinct_on(Extraction.document_id, Extraction.part))
            .order_by(Extraction.document_id, Extraction.part, Extraction.created_at.desc())
        )

    def _filtered(latest: bool, state: str | None, kind: str | None, q: str | None):
        query = select(Extraction, Document).join(Document, Document.id == Extraction.document_id)
        if latest:
            query = query.where(Extraction.id.in_(_latest_ids()))
        if state:
            wanted = [s.strip() for s in state.split(",") if s.strip()]
            unknown = set(wanted) - set(STATE_FILTERS)
            if unknown:
                raise Problem(422, "unknown_state", "Unknown state", ", ".join(sorted(unknown)))
            query = query.where(or_(*(STATE_FILTERS[s] for s in wanted)))
        if kind:
            k = Extraction.result["document_type"]["kind"].astext
            if kind == "other":
                query = query.where(or_(k.is_(None), k.not_in(MAIN_KINDS)))
            elif kind in MAIN_KINDS:
                query = query.where(k == kind)
            else:
                raise Problem(422, "unknown_kind", "Unknown document kind", kind)
        if q and q.strip():
            # A literal search: % and _ typed by the user match themselves.
            pattern = (
                "%"
                + q.strip()[:100].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                + "%"
            )

            def effective(name):
                return func.coalesce(
                    Extraction.reviewed[name]["value"].astext,
                    Extraction.result["fields"][name]["value"].astext,
                )

            query = query.where(
                or_(
                    Document.original_name.ilike(pattern, escape="\\"),
                    effective("supplier_name").ilike(pattern, escape="\\"),
                    effective("document_number").ilike(pattern, escape="\\"),
                )
            )
        return query

    @routes.get("/v1/overview")
    def overview() -> dict:
        """Figures for the Overview page, over every document's latest reading
        (reporting.overview says what each one means and what it does not)."""
        with db.session_scope(config.database_url) as session:
            loaded = session.execute(
                select(
                    Extraction.id,
                    Extraction.document_id,
                    Document.original_name,
                    Extraction.status,
                    Extraction.action,
                    Extraction.review_status,
                    Extraction.result["document_type"]["kind"].astext,
                    Extraction.result["fields"],
                    Extraction.reviewed,
                    Document.created_at,  # uploaded (the daily counts)
                    Extraction.finished_at,
                )  # fmt: skip
                .join(Document, Document.id == Extraction.document_id)
                .where(Extraction.id.in_(_latest_ids()))
            ).all()
            decisions = session.execute(
                select(Extraction.finished_at, ReviewEvent.created_at)
                .join(ReviewEvent, ReviewEvent.extraction_id == Extraction.id)
                .where(
                    ReviewEvent.action.in_(("approve", "reject")),
                    Extraction.id.in_(_latest_ids()),
                )
            ).all()
        rows = [
            reporting.Row(
                extraction_id=str(i),
                document_id=str(d),
                original_name=name,
                status=s,
                action=a,
                review_status=r,
                kind=k,
                values=reporting.summary_values({"fields": f} if f else None, rev),
                created_at=c,
                finished_at=fin,
            )  # fmt: skip
            for i, d, name, s, a, r, k, f, rev, c, fin in loaded
        ]
        return reporting.overview(rows, list(decisions), dt.datetime.now(dt.UTC).date())

    @routes.get("/v1/events")
    def all_events(
        limit: int = 50, offset: int = 0, reviewer: str | None = None, action: str | None = None
    ) -> dict:
        """The audit trail across documents, newest first (read-only, like every GET)."""
        limit, offset = max(1, min(limit, 200)), max(0, offset)
        query = (
            select(ReviewEvent, Document.original_name, Extraction.id)
            .outerjoin(Extraction, Extraction.id == ReviewEvent.extraction_id)
            .outerjoin(Document, Document.id == Extraction.document_id)
        )
        if reviewer:
            query = query.where(ReviewEvent.reviewer == reviewer)
        if action:
            query = query.where(ReviewEvent.action == action)
        with db.session_scope(config.database_url) as session:
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.execute(
                query.order_by(ReviewEvent.id.desc()).limit(limit).offset(offset)
            ).all()
            reviewers = session.scalars(
                select(ReviewEvent.reviewer).distinct().order_by(ReviewEvent.reviewer)
            ).all()
            return {
                "events": [
                    {
                        "at": r.created_at.isoformat(),
                        "reviewer": r.reviewer,
                        "action": r.action,
                        "field": r.field,
                        "old_value": r.old_value,
                        "new_value": r.new_value,
                        "machine_value": r.machine_value,
                        "note": r.note,
                        "version": r.version,
                        "extraction_id": str(eid) if eid else None,
                        "original_name": name,
                    }
                    for r, name, eid in rows
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
                "reviewers": list(reviewers),
            }

    @routes.get("/v1/extractions/stream")
    async def stream_extractions(request: Request) -> StreamingResponse:
        """Server-Sent Events: one `change` event per extraction change (api/live.py)."""
        return StreamingResponse(
            live.extraction_changes(config.database_url, request.is_disconnected),
            media_type="text/event-stream",
            # no-transform: no proxy may buffer or compress the stream.
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @routes.get("/v1/extractions/{extraction_id}/page.png")
    def page_image(extraction_id: uuid.UUID) -> FileResponse:
        with db.session_scope(config.database_url) as session:
            extraction = session.get(Extraction, extraction_id)
            sha = extraction.page_image_sha256 if extraction else None
        if not sha or not blobs.exists(sha):
            raise Problem(404, "not_found", "No page image for this extraction")
        return FileResponse(blobs.path(sha), media_type="image/png")

    @routes.get("/v1/extractions/{extraction_id}")
    def get_extraction(extraction_id: uuid.UUID) -> dict:
        return api.get_extraction(extraction_id)

    @routes.get("/v1/extractions/{extraction_id}/events")
    def events(extraction_id: uuid.UUID) -> dict:
        with db.session_scope(config.database_url) as session:
            rows = session.scalars(
                select(ReviewEvent)
                .where(ReviewEvent.extraction_id == extraction_id)
                .order_by(ReviewEvent.id)
            ).all()
            return {
                "events": [
                    {
                        "at": r.created_at.isoformat(),
                        "reviewer": r.reviewer,
                        "action": r.action,
                        "field": r.field,
                        "old_value": r.old_value,
                        "new_value": r.new_value,
                        "note": r.note,
                        "machine_value": r.machine_value,
                        "version": r.version,
                    }
                    for r in rows
                ]
            }

    return routes
