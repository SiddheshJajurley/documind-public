"""What every group of API routes shares: the settings, errors as RFC 9457 problems, who is
asking, and how an extraction is shown."""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from documind import review as rv
from documind.config import AppConfig
from documind.storage import db
from documind.storage.blobs import BlobStore
from documind.storage.models import Extraction
from documind.verification import discrepancies as vd


def problem_response(status: int, code: str, title: str, detail: str = "") -> JSONResponse:
    body = {
        "type": f"https://documind.local/problems/{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
    }
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


class Problem(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str = ""):
        super().__init__(detail or title)
        self.status, self.code, self.title, self.detail = status, code, title, detail


@dataclass(frozen=True)
class Api:
    """Given to each module's `routes(api)`."""

    config: AppConfig
    blobs: BlobStore
    defer: Callable[[uuid.UUID], object]  # queues the job that reads an extraction

    @property
    def accounts_on(self) -> bool:
        return self.config.auth == "accounts"

    def require_key(self, request: Request) -> None:
        if self.config.api_key and not hmac.compare_digest(
            request.headers.get("x-api-key", ""), self.config.api_key
        ):
            raise Problem(401, "unauthorized", "A valid X-API-Key header is required")

    def reviewer_of(self, request: Request, typed: str | None) -> str:
        """Who reviews: the signed-in reviewer or admin; in development, the typed name."""
        if self.accounts_on:
            principal = request.state.principal
            if principal is None or not principal.can_review:
                raise Problem(403, "forbidden", "Reviewing needs a signed-in reviewer")
            return principal.username
        self.require_key(request)
        if not (typed or "").strip():
            raise Problem(422, "reviewer_required", "Say who reviews (reviewer)")
        return typed.strip()

    def get_extraction(self, extraction_id: uuid.UUID) -> dict:
        with db.session_scope(self.config.database_url) as session:
            extraction = session.get(Extraction, extraction_id)
            if extraction is None:
                raise Problem(404, "not_found", "No such extraction")
            return extraction_json(extraction, with_result=True)


def extraction_json(e: Extraction, with_result: bool = False) -> dict:
    out = {
        "id": str(e.id),
        "document_id": str(e.document_id),
        "status": e.status,
        "action": e.action,
        "attempts": e.attempts,
        "has_page_image": e.page_image_sha256 is not None,
        "error": {"code": e.error_code, "message": e.error_message} if e.error_code else None,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "finished_at": e.finished_at.isoformat() if e.finished_at else None,
        "version": e.version,
        "review_status": e.review_status,
        "config_sha256": e.config_sha256,
        "part": e.part,
        "parts": e.parts,
        "page_from": e.page_from,
        "page_to": e.page_to,
    }
    if with_result:
        out["result"] = e.result
        if e.result is None:
            out["review"] = None  # nothing to verify yet: not "nothing found"
        else:
            v = vd.verify(e.result, e.reviewed, e.reviewed_items, e.resolved_discrepancies)
            out["review"] = {
                "fields": e.reviewed or {},
                "values": v.values,
                "checks": v.checks,
                "blockers": rv.approval_blockers(
                    v.values,
                    v.checks,
                    [],
                    rv.required_for(e.result),
                    v.open_critical,
                    rv.unchecked_marks(e.result, e.reviewed, v.items),
                ),
                "items": v.items,
                "discrepancies": v.discrepancies,
                "counts": v.counts,
                "verification": {"version": vd.VERSION, "kinds": list(vd.KINDS)},
            }
    return out
