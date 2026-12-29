"""Uploading, reading and deleting documents.

Uploads follow the OWASP file-upload advice: the size is enforced while streaming, the type is
sniffed from the bytes, and the stored name is the content hash."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from documind.api.common import Api, Problem, extraction_json
from documind.fingerprint import fingerprint_sha256
from documind.ingestion.images import sniff_format
from documind.storage import db, lifecycle
from documind.storage.models import Document, Extraction

CHUNK = 1024 * 1024
MEDIA_TYPES = {"pdf": "application/pdf", "jpeg": "image/jpeg", "png": "image/png"}


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    """Read in chunks and stop as soon as the limit is passed: a huge upload is never fully
    held in memory."""
    chunks, size = [], 0
    while chunk := await file.read(CHUNK):
        size += len(chunk)
        if size > limit:
            raise Problem(
                413, "upload_too_large", "The file is too large", f"limit is {limit} bytes"
            )
        chunks.append(chunk)
    return b"".join(chunks)


def routes(api: Api) -> APIRouter:
    routes = APIRouter()
    config = api.config
    blobs = api.blobs
    defer = api.defer
    accounts_on = api.accounts_on
    require_key = api.require_key

    @routes.post("/v1/documents", status_code=202)
    async def upload(file: UploadFile) -> JSONResponse:
        data = await _read_limited(file, config.max_upload_bytes)
        if not data:
            raise Problem(400, "empty_file", "The file is empty")
        kind = "pdf" if data.startswith(b"%PDF") else sniff_format(data)
        if kind not in MEDIA_TYPES:
            raise Problem(415, "unsupported_media_type", "Only PDF, JPEG and PNG are accepted")
        name = (file.filename or "")[:255] or None

        def store() -> tuple[Document, Extraction, bool, dict]:
            # What would produce this extraction (ADR-0069), before any lock is taken: it may ask
            # the LLM server which model it serves.
            record = config.fingerprint()
            with db.session_scope(config.database_url) as session:
                # The file and its row together, under the content's lock (ADR-0068).
                document, _ = lifecycle.store_original(
                    session, blobs, data, MEDIA_TYPES[kind], name
                )
                extraction, created = db.get_or_create_extraction(
                    session, document.id, fingerprint_sha256(record), record
                )
                return document, extraction, created, extraction_json(extraction)

        # Disk and database work, which may wait for the content's lock: off the event loop.
        document, extraction, created, payload = await run_in_threadpool(store)
        if created:
            try:
                defer(extraction.id)
            except AlreadyEnqueued:
                pass  # a job for this extraction is already waiting: nothing to add
        location = f"/v1/extractions/{extraction.id}"
        payload["document_id"] = str(document.id)
        payload["deduplicated"] = not created
        return JSONResponse(payload, status_code=202, headers={"Location": location})

    @routes.delete("/v1/documents/{document_id}")
    def delete_document(
        request: Request, document_id: uuid.UUID, by: str | None = None, reason: str | None = None
    ) -> dict:
        if accounts_on:
            principal = request.state.principal
            if principal is None or not principal.is_admin:
                raise Problem(403, "forbidden", "Deleting needs an admin")
            by = principal.username
        else:
            require_key(request)
            if not (by or "").strip() or len(by) > 100:
                raise Problem(422, "by_required", "Say who deletes (by=name)")
        deleted = lifecycle.delete_document(config.database_url, blobs, document_id, by, reason)
        if deleted is None:
            raise Problem(404, "not_found", "No such document")
        return {"deleted": deleted.__dict__}

    @routes.get("/v1/documents/{document_id}")
    def get_document(document_id: uuid.UUID) -> dict:
        with db.session_scope(config.database_url) as session:
            document = session.get(Document, document_id)
            if document is None:
                raise Problem(404, "not_found", "No such document")
            extractions = session.scalars(
                select(Extraction).where(Extraction.document_id == document_id)
            ).all()
            return {
                "id": str(document.id),
                "sha256": document.sha256,
                "media_type": document.media_type,
                "size_bytes": document.size_bytes,
                "original_name": document.original_name,
                "created_at": document.created_at.isoformat(),
                "extractions": [extraction_json(e) for e in extractions],
            }

    @routes.get("/v1/documents/{document_id}/file")
    def document_file(document_id: uuid.UUID) -> FileResponse:
        """The original upload, as a download (never shown inline: it is untrusted content)."""
        with db.session_scope(config.database_url) as session:
            document = session.get(Document, document_id)
            if document is None:
                raise Problem(404, "not_found", "No such document")
            sha, media, name = document.sha256, document.media_type, document.original_name
        if not blobs.exists(sha):
            raise Problem(404, "not_found", "The file is no longer stored")
        # The stored type was sniffed from the bytes at upload: one of MEDIA_TYPES' values.
        known = {v: k for k, v in MEDIA_TYPES.items()}
        extension = {"pdf": "pdf", "jpeg": "jpg", "png": "png"}.get(known.get(media, ""), "bin")
        return FileResponse(
            blobs.path(sha),
            media_type=media if media in known else "application/octet-stream",
            filename=name or f"document.{extension}",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )

    return routes
