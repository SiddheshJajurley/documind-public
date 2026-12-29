"""The web pages (static files that call the JSON API), /healthz and /metrics."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import text

from documind.api.common import Api
from documind.storage import db

WEB = Path(__file__).resolve().parents[1] / "web" / "static"


def routes(api: Api) -> APIRouter:
    routes = APIRouter()
    config = api.config

    # The application shell (design-system/MASTER.md §9): one static page per area.
    @routes.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(WEB / "overview.html")

    @routes.get("/documents", include_in_schema=False)
    @routes.get("/approvals", include_in_schema=False)
    def documents_page() -> FileResponse:
        return FileResponse(WEB / "documents.html")

    @routes.get("/audit", include_in_schema=False)
    def audit_page() -> FileResponse:
        return FileResponse(WEB / "audit.html")

    @routes.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        return FileResponse(WEB / "login.html")

    @routes.get("/review/{extraction_id}", include_in_schema=False)
    def review(extraction_id: uuid.UUID) -> FileResponse:
        return FileResponse(WEB / "review.html")

    @routes.get("/metrics", include_in_schema=False)
    def metrics() -> PlainTextResponse:
        from documind.api.metrics import render
        from documind.ocr.setup import ocr_setup_id

        settings = {"ocr": ocr_setup_id(), "llm_mode": config.extraction.llm_mode}
        with db.session_scope(config.database_url) as session:
            body = render(session, settings)
        return PlainTextResponse(body, media_type="text/plain; version=0.0.4")

    @routes.get("/healthz")
    def health() -> dict:
        with db.session_scope(config.database_url) as session:
            session.execute(text("SELECT 1"))
            queue = session.execute(
                text("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")
            ).scalar_one()
        return {"database": "ok", "queue_schema": bool(queue)}

    return routes
