"""Database engine, sessions and the small repository the API and the worker share.

Idempotency lives here (docs/STAGE_1_6_DESIGN.md):
- one document row per sha256, and one extraction row per (document, settings): inserting
  again returns the existing row (INSERT ... ON CONFLICT DO NOTHING, then SELECT), so two
  concurrent uploads of the same file cannot create two rows;
- `start_attempt` counts every run, including runs of a worker that later died;
- `finish` overwrites the extraction's result: running a job twice leaves one result.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import case, create_engine, exists, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from documind.storage.models import Document, Extraction


@lru_cache(maxsize=4)
def engine_for(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


@contextmanager
def session_scope(url: str) -> Iterator[Session]:
    """One transaction: committed on success, rolled back on any exception."""
    session = sessionmaker(engine_for(url), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


# The class key of DocuMind's content locks ("DMBL"), so they cannot meet another user's locks.
CONTENT_LOCK_CLASS = 0x444D424C


def lock_content(session: Session, sha256: str) -> None:
    """Hold the lock of one content hash until this transaction ends (ADR-0068).

    The blob store has no transactions, so files and the rows that point to them are kept in
    step by this lock: a file is written, and the row that refers to it committed, under it; a
    file is removed only under it, after checking that no row refers to it. It is a PostgreSQL
    advisory lock, so it holds across the API, the workers and every container sharing the
    database (a Python lock would not). Transaction-scoped: a crash releases it."""
    key = int.from_bytes(bytes.fromhex(sha256[:8]), "big", signed=True)
    session.execute(
        text("SELECT pg_advisory_xact_lock(:class_key, :key)"),
        {"class_key": CONTENT_LOCK_CLASS, "key": key},
    )


def live_jobs(session: Session) -> set[str]:
    """The ids of extractions with a job waiting or running. Empty without the queue's tables."""
    if not session.scalar(text("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")):
        return set()
    return set(
        session.scalars(
            text(
                "SELECT args->>'extraction_id' FROM procrastinate_jobs"
                " WHERE status IN ('todo', 'doing') AND args ? 'extraction_id'"
            )
        )
    )


def blob_referenced(session: Session, sha256: str) -> bool:
    """Does any row use this content: a document's original or an extraction's page image?"""
    return bool(
        session.scalar(
            select(
                exists().where(Document.sha256 == sha256)
                | exists().where(Extraction.page_image_sha256 == sha256)
            )
        )
    )


def get_or_create_document(
    session: Session, sha256: str, media_type: str, size_bytes: int, original_name: str | None
) -> tuple[Document, bool]:
    inserted = session.execute(
        insert(Document)
        .values(
            id=uuid.uuid4(),
            sha256=sha256,
            media_type=media_type,
            size_bytes=size_bytes,
            original_name=original_name,
        )
        .on_conflict_do_nothing(index_elements=["sha256"])
        .returning(Document.id)
    ).scalar_one_or_none()
    document = session.execute(select(Document).where(Document.sha256 == sha256)).scalar_one()
    return document, inserted is not None


def get_or_create_extraction(
    session: Session,
    document_id: uuid.UUID,
    config_sha256: str,
    fingerprint: dict | None = None,
) -> tuple[Extraction, bool]:
    """`fingerprint`: the record `config_sha256` is the hash of (ADR-0069), kept with a new row."""
    inserted = session.execute(
        insert(Extraction)
        .values(
            id=uuid.uuid4(),
            document_id=document_id,
            config_sha256=config_sha256,
            fingerprint=fingerprint,
        )
        .on_conflict_do_nothing(constraint="uq_extraction_document_config_part")
        .returning(Extraction.id)
    ).scalar_one_or_none()
    extraction = session.execute(
        select(Extraction).where(
            Extraction.document_id == document_id,
            Extraction.config_sha256 == config_sha256,
            Extraction.part == 0,
        )
    ).scalar_one()
    return extraction, inserted is not None


def start_attempt(session: Session, extraction_id: uuid.UUID) -> Extraction | None:
    """None when the extraction no longer exists (its document was deleted, Stage 4.3).

    A row a person has started reviewing (`review_status` set) is returned untouched: the caller
    must not run it again (audit F-01). Delivery is at-least-once, so a job can come back after
    its result was committed and a review began; running it would overwrite the reading the
    reviewer is working on."""
    session.execute(
        update(Extraction)
        .where(Extraction.id == extraction_id, Extraction.review_status.is_(None))
        .values(
            status="running",
            attempts=Extraction.attempts + 1,
            started_at=dt.datetime.now(dt.UTC),
        )
    )
    return session.get(Extraction, extraction_id, populate_existing=True)


def finish(
    session: Session,
    extraction_id: uuid.UUID,
    status: str,
    action: str | None = None,
    result: dict | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    page_image_sha256: str | None = None,
    part_info: dict | None = None,
    fingerprint: dict | None = None,
) -> bool:
    """False when nothing was written: the extraction no longer exists (deleted while it was
    processed), or a person has started reviewing it (audit F-01: never overwrite a reviewed
    reading, never blank an approved result on an error path). A new result bumps `version`,
    so a review page opened on the previous reading gets 409 instead of confirming values it
    never showed. `fingerprint`: the worker's own record of what produced it (ADR-0069)."""
    extra = {"fingerprint": fingerprint} if fingerprint is not None else {}
    if result is not None:  # replacing an earlier reading: a new version; the first one: 1
        extra["version"] = case(
            (Extraction.result.is_(None), Extraction.version), else_=Extraction.version + 1
        )
    done = session.execute(
        update(Extraction)
        .where(Extraction.id == extraction_id, Extraction.review_status.is_(None))
        .values(
            status=status,
            action=action,
            result=result,
            error_code=error_code,
            error_message=error_message,
            page_image_sha256=page_image_sha256,
            finished_at=dt.datetime.now(dt.UTC) if status != "queued" else None,
            **(part_info or {}),
            **extra,
        )
    ).rowcount
    return bool(done)


def save_part(
    session: Session,
    first: Extraction,
    part: int,
    parts: int,
    page_from: int,
    page_to: int,
    action: str,
    result: dict,
    page_image_sha256: str | None,
    fingerprint: dict | None = None,
) -> uuid.UUID | None:
    """Part `part` (> 0) of the file `first` (part 0) was made from: inserted, or overwritten when
    the job runs again (one row per document, settings and part), unless a person has started
    reviewing that part: then nothing is written and None is returned (audit F-01)."""
    now = dt.datetime.now(dt.UTC)
    values = {
        "status": "succeeded",
        "action": action,
        "result": result,
        "page_image_sha256": page_image_sha256,
        "parts": parts,
        "page_from": page_from,
        "page_to": page_to,
        "attempts": first.attempts,
        "started_at": first.started_at,
        "finished_at": now,
        "error_code": None,
        "error_message": None,
        "fingerprint": fingerprint,
    }
    statement = (
        insert(Extraction)
        .values(
            id=uuid.uuid4(),
            document_id=first.document_id,
            config_sha256=first.config_sha256,
            part=part,
            **values,
        )
        .on_conflict_do_update(
            constraint="uq_extraction_document_config_part",
            set_=values | {"version": Extraction.version + 1},
            where=Extraction.review_status.is_(None),
        )
        .returning(Extraction.id)
    )
    return session.execute(statement).scalar_one_or_none()


def supplier_memory(session: Session, exclude_document: uuid.UUID | None = None):
    """The supplier memory (ADR-0064) from what is confirmed: extractions a person approved
    (with their corrections), and accepted text-layer documents (exact text). Never unreviewed
    OCR. The document being processed is left out, so reprocessing it is not a duplicate."""
    from documind.suppliers import InMemorySuppliers  # noqa: PLC0415

    memory = InMemorySuppliers()
    fields = Extraction.result["fields"]
    # Only what the memory keeps: a stored result also holds every word of the page and its box,
    # and this runs for every document processed (ADR-0076).
    query = select(
        fields["supplier_name"]["value"].astext,
        fields["document_number"]["value"].astext,
        Extraction.result["document_type"]["kind"].astext,
        Extraction.reviewed["supplier_name"],
        Extraction.reviewed["document_number"],
    ).where(
        Extraction.status == "succeeded",
        (Extraction.review_status == "approved")
        | (
            (Extraction.action == "accept")
            & (Extraction.result["source"]["path"].astext == "text_layer")
        ),
    )
    if exclude_document is not None:
        query = query.where(Extraction.document_id != exclude_document)
    for supplier, number, kind, new_supplier, new_number in session.execute(query):
        memory.confirm(
            new_supplier["value"] if new_supplier else supplier,
            new_number["value"] if new_number else number,
            kind,
        )
    return memory
