"""HTTP API (FastAPI, ADR-0012). Design: docs/STAGE_1_6_DESIGN.md, HTTP API.

    POST /v1/documents            upload (multipart, field "file") -> 202 + Location
    GET  /v1/extractions          recent extractions, newest first (?limit=50)
    GET  /v1/extractions/stream   Server-Sent Events: a `change` event per extraction change
    GET  /v1/extractions/{id}     status, attempts, and the extraction JSON when finished
    GET  /v1/extractions/{id}/page.png   the page image the evidence boxes refer to
    GET  /v1/documents/{id}       document metadata and its extractions
    GET  /healthz                 database and queue schema
    GET  /metrics                 Prometheus text: counts, decisions, reasons, timings (4.4)

Review (Stage 4.1, docs/PHASE4_DESIGN.md; writes need X-API-Key when DOCUMIND_API_KEY is set):
    PATCH /v1/extractions/{id}/fields/{name}   correct or confirm a value (expected_version)
    POST  /v1/extractions/{id}/approve         approve (required values, failed rules overridden)
    POST  /v1/extractions/{id}/reject          reject, with a note
    GET   /v1/extractions/{id}/events          the audit trail

Verification (ADR-0072, docs/VERIFICATION_DESIGN.md; same locking and audit as above):
    PATCH /v1/extractions/{id}/items/{row}      correct, confirm, remove or restore a line item
    POST  /v1/extractions/{id}/items            add a line item
    POST  /v1/extractions/{id}/discrepancies/{discrepancy_id}/resolve   keep a value, with a reason
Every read of a finished extraction carries `review.items`, `review.discrepancies`,
`review.counts` and `review.verification`; an open critical discrepancy blocks approval.
    DELETE /v1/documents/{id}?by=&reason=     delete everything of a document (Stage 4.3)

Optimistic locking: every write names the `version` it was based on; if the extraction changed
since (another reviewer, another tab), the write is refused with 409 and nothing is lost.

Accounts (Stage 6.4, docs/DEPLOYMENT_DESIGN.md, ADR-0042), with DOCUMIND_AUTH=accounts:
    POST   /v1/session        sign in ({username, password}) -> session cookie
    GET    /v1/session        who is signed in
    DELETE /v1/session        sign out
Every page and endpoint then needs a session, except /login, /healthz and the static files.
Reviewers upload, read and review; admins also delete. The API key (X-API-Key) is a program's:
upload and read only. A write sent with the session cookie must come from DOCUMIND_PUBLIC_ORIGIN
(its `Origin` header), so another site cannot act through a signed-in browser. The audit trail
records the account; the typed `reviewer` / `by` are ignored. With DOCUMIND_AUTH=off
(development, the default) everything works as before.

Uploads follow the OWASP file-upload advice: the size is enforced while streaming (413 as soon
as the limit is passed), the type is sniffed from the bytes (the name and the Content-Type
header are not trusted), and the stored name is the content hash. Errors are RFC 9457
`application/problem+json`. Writes (review) need the static API key when one is configured;
bind to 127.0.0.1 only (accounts and TLS: Phase 6).

This module builds the application and decides who may ask; the routes are in `session`,
`documents`, `extractions`, `review` and `pages`, and what they share in `common`.
"""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from documind import accounts
from documind.accounts import Principal
from documind.api import documents, extractions, pages, review, session
from documind.api.common import Api, Problem, problem_response
from documind.api.session import COOKIE
from documind.config import AppConfig
from documind.storage.blobs import BlobStore

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
log = logging.getLogger("documind.api")


def create_app(config: AppConfig | None = None, defer=None) -> FastAPI:
    """`defer(extraction_id)` queues a job; by default the Procrastinate task (tests may pass
    their own)."""
    config = config or AppConfig.from_env()
    blobs = BlobStore(config.blob_dir)

    if defer is None:
        from documind.jobs.queue import job_app, queue_document

        defer = queue_document

        @asynccontextmanager
        async def lifespan(app: FastAPI):
            with job_app.open():
                yield

    else:

        @asynccontextmanager
        async def lifespan(app: FastAPI):
            yield

    app = FastAPI(title="DocuMind", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(Problem)
    async def problem(request: Request, exc: Problem) -> JSONResponse:
        return problem_response(exc.status, exc.code, exc.title, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        """A request the API cannot read, as RFC 9457 like every other error. Where and why only:
        FastAPI's default body echoes each invalid field's `input`, a password included on
        sign-in (audit F-22)."""
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg', 'invalid')}"
            for e in exc.errors()
        )
        return problem_response(422, "invalid_request", "Invalid request", detail)

    config.check()  # ADR-0070: also for a config built some other way; fails closed
    api = Api(config, blobs, defer)
    accounts_on = api.accounts_on
    if not accounts_on:
        log.warning(
            "sign-in is off (DOCUMIND_AUTH=off): for development only",
            extra={"code": "auth_off"},
        )

    def same_origin(request: Request) -> bool:
        return request.headers.get("origin", "").rstrip("/") == config.public_origin

    @app.middleware("http")
    async def revalidate_pages(request: Request, call_next):
        """Pages and their scripts are checked again on every load (cheap with the ETag), so a
        browser never runs an old review.js against a new review.html after an update."""
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/static/") or path in ("/", "/login") or path.startswith("/review/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        """Stage 6.4: who is asking, before anything else runs (accounts mode only)."""
        request.state.principal = None
        if not accounts_on:
            return await call_next(request)
        path, method = request.url.path, request.method
        if path == "/v1/session" and method == "POST":
            if not same_origin(request):
                return problem_response(403, "cross_origin", "Sign in from DocuMind's own page")
            return await call_next(request)
        if path.startswith("/static/") or path in ("/login", "/healthz"):
            return await call_next(request)
        token = request.cookies.get(COOKIE)
        principal = (
            await run_in_threadpool(accounts.session_principal, config.database_url, token)
            if token
            else None
        )
        by_cookie = principal is not None
        if principal is None and config.api_key:
            key = request.headers.get("x-api-key", "")
            if hmac.compare_digest(key, config.api_key):
                principal = Principal("api-key", "api_key")
        if principal is None:
            if path.startswith("/v1/") or path == "/metrics":
                return problem_response(401, "sign_in_required", "Sign in first")
            return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
        if principal.role == "api_key":
            readable = method in SAFE_METHODS and path.startswith("/v1/")
            if not (readable or (method == "POST" and path == "/v1/documents")):
                return problem_response(403, "forbidden", "The API key may only upload and read")
        if by_cookie and method not in SAFE_METHODS and not same_origin(request):
            return problem_response(
                403, "cross_origin", "This request did not come from DocuMind's page"
            )
        request.state.principal = principal
        return await call_next(request)

    for module in (session, documents, extractions, review, pages):
        app.include_router(module.routes(api))
    # Review pages (docs/REVIEW_PAGE_DESIGN.md): static files that call the JSON API above.
    app.mount("/static", StaticFiles(directory=pages.WEB), name="static")
    return app
