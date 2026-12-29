"""Data lifecycle (Stage 4.3, docs/PHASE4_DESIGN.md): delete a document completely, purge old
ones (retention), and check that the database and the blob store agree (`fsck`).

**Files and rows** (ADR-0068). The blob store has no transactions, and the same content can be
uploaded again, or be another extraction's page image, at any moment. Two rules, under the
content's lock (`db.lock_content`, a PostgreSQL advisory lock every process shares):
- a file is written in the transaction that commits the row pointing to it
  (`store_original`; the worker for page images);
- a file is removed only after checking, in a transaction of its own, that no row refers to it
  (`remove_if_unreferenced`). Deletion, fsck repair and the worker's clean-up all go through it.
So no committed row points to a missing file, and a referenced file is never removed. A crash
can only leave an orphan file, which fsck finds and removes by the same rule.

**Deleting** a document removes, in one transaction: its extractions, their review events (the
audit's append-only trigger allows it only inside this transaction, `documind.purge = on`), and
the document row; then, after the commit, the original file and the page images that nothing
else uses. A file the store refuses to delete is logged and counted (`blobs_failed`); the rows
stay deleted and fsck removes the file later. What stays is a **tombstone** in the audit:
`document_deleted`, the file's hash, when, by whom and why, and nothing of its content.

A job still queued for a deleted document finds no row and does nothing; a job running at the
moment of deletion notices when it tries to write its result, and removes the page image it had
just stored (`jobs/tasks.py`). Whatever a crash leaves behind, `fsck` finds.

**fsck** reports:
- `orphan_blob`: a stored file no row refers to;
- `missing_blob`: a row whose file is gone;
- `corrupt_blob`: a file whose bytes no longer match its hash;
- `stale_temp`: a half-written upload older than an hour;
- `stuck_extraction`: `running` for over STUCK_AFTER with no live job;
- `lost_job`: `queued` for over LOST_AFTER with no job in the queue: nothing will ever run it
  (`admin requeue` does);
- `dangling_events`: review events of an extraction that no longer exists.
`repair=True` removes orphans, stale temp files and dangling events, and marks stuck extractions
failed. A missing or corrupt original cannot be repaired: it is reported for a person. A failed
or lost extraction runs again with `python -m documind admin requeue`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import time
import uuid
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select, text, update

from documind.storage import db
from documind.storage.blobs import BlobStore
from documind.storage.models import Document, Extraction, ReviewEvent, User

logger = logging.getLogger(__name__)
STUCK_AFTER = dt.timedelta(minutes=30)
LOST_AFTER = dt.timedelta(minutes=10)
STALE_TEMP_SECONDS = 3600


@dataclass
class Deleted:
    document_id: str
    sha256: str
    extractions: int
    events: int
    blobs: int
    blobs_failed: int = 0  # files the store refused to delete: fsck removes them later


def store_original(
    session, blobs: BlobStore, data: bytes, media_type: str, original_name: str | None
) -> tuple[Document, bool]:
    """An uploaded file and its document row, in the caller's transaction, under the content's
    lock: until the transaction commits, nothing can remove the file (ADR-0068)."""
    sha256 = hashlib.sha256(data).hexdigest()
    db.lock_content(session, sha256)
    blobs.put_bytes(data)  # writes it again if a deletion removed it a moment ago
    return db.get_or_create_document(session, sha256, media_type, len(data), original_name)


def remove_if_unreferenced(database_url: str, blobs: BlobStore, sha256: str) -> bool:
    """Remove a file if, under its lock, no row refers to it. True if a file was removed."""
    with db.session_scope(database_url) as session:
        db.lock_content(session, sha256)
        if db.blob_referenced(session, sha256):
            return False
        existed = blobs.exists(sha256)
        blobs.delete(sha256)
        return existed


def delete_document(
    database_url: str, blobs: BlobStore, document_id: uuid.UUID, by: str, reason: str | None = None
) -> Deleted | None:
    """Everything of one document, or None if there is no such document."""
    with db.session_scope(database_url) as session:
        document = session.get(Document, document_id, with_for_update=True)
        if document is None:
            return None
        sha = document.sha256
        rows = session.execute(
            select(Extraction.id, Extraction.page_image_sha256).where(
                Extraction.document_id == document_id
            )
        ).all()
        ids = [r.id for r in rows]
        pages = {r.page_image_sha256 for r in rows if r.page_image_sha256}
        session.execute(text("SET LOCAL documind.purge = 'on'"))
        events = (
            session.execute(delete(ReviewEvent).where(ReviewEvent.extraction_id.in_(ids))).rowcount
            if ids
            else 0
        )
        session.execute(delete(Extraction).where(Extraction.document_id == document_id))
        session.delete(document)
        session.add(
            ReviewEvent(
                document_sha256=sha, reviewer=by[:100], action="document_deleted", note=reason
            )
        )
    # After the commit, each file this document used, unless something else uses it now (a page
    # image shared with another extraction, or the same bytes uploaded again meanwhile).
    removed = failed = 0
    for blob in sorted({sha, *pages}):
        try:
            removed += remove_if_unreferenced(database_url, blobs, blob)
        except OSError as e:
            failed += 1
            logger.warning(
                "blob not deleted; fsck --repair will remove it",
                extra={"sha256": blob, "error": type(e).__name__},
            )
    return Deleted(str(document_id), sha, len(ids), events, removed, failed)


def purge_older_than(
    database_url: str, blobs: BlobStore, days: int, now: dt.datetime | None = None
) -> list[Deleted]:
    """Retention: every document uploaded more than `days` days ago."""
    cutoff = (now or dt.datetime.now(dt.UTC)) - dt.timedelta(days=days)
    with db.session_scope(database_url) as session:
        old = list(session.scalars(select(Document.id).where(Document.created_at < cutoff)))
    reason = f"retention: older than {days} days"
    return [d for i in old if (d := delete_document(database_url, blobs, i, "retention", reason))]


WORKER_ALIVE_SECONDS = 60  # a worker writes its heartbeat every 5 s


def status(database_url: str) -> dict:
    """What `documind doctor` asks from outside: quick counts, no file is read."""
    from alembic.script import ScriptDirectory  # noqa: PLC0415

    from documind.storage.migrate import alembic_config  # noqa: PLC0415

    with db.session_scope(database_url) as session:
        queue = session.scalar(text("SELECT to_regclass('procrastinate_workers') IS NOT NULL"))
        seen = queue and session.scalar(
            text(
                "SELECT extract(epoch FROM now() - max(last_heartbeat)) FROM procrastinate_workers"
            )
        )
        seen = float(seen) if queue and seen is not None else None
        waiting = list(session.scalars(select(Extraction.id).where(Extraction.status == "queued")))
        old = set(
            session.scalars(
                select(Extraction.id).where(
                    Extraction.status == "queued",
                    Extraction.created_at < dt.datetime.now(dt.UTC) - LOST_AFTER,
                )
            )
        )
        live = db.live_jobs(session) if old else set()
        return {
            "migration": session.scalar(text("SELECT version_num FROM alembic_version")),
            "migration_wanted": ScriptDirectory.from_config(
                alembic_config(database_url)
            ).get_current_head(),
            "worker_alive": seen is not None and seen < WORKER_ALIVE_SECONDS,
            "worker_seen_seconds": seen,
            "waiting": len(waiting),
            "failed": session.scalar(
                select(func.count()).select_from(Extraction).where(Extraction.status == "failed")
            ),
            "lost": sum(str(i) not in live for i in old),
            "admins": session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == "admin", User.disabled.is_(False))
            ),
        }


@dataclass
class FsckReport:
    problems: list[dict] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)
    checked: dict = field(default_factory=dict)

    @property
    def clean(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict:
        return {
            "clean": self.clean,
            "checked": self.checked,
            "problems": self.problems,
            "repaired": self.repaired,
        }


def fsck(database_url: str, blobs: BlobStore, repair: bool = False) -> FsckReport:
    report = FsckReport()
    now = dt.datetime.now(dt.UTC)
    with db.session_scope(database_url) as session:
        originals = set(session.scalars(select(Document.sha256)))
        pages = set(
            session.scalars(
                select(Extraction.page_image_sha256).where(
                    Extraction.page_image_sha256.is_not(None)
                )
            )
        )
        extraction_ids = set(session.scalars(select(Extraction.id)))
        dangling = sorted(
            {
                str(e)
                for e in session.scalars(
                    select(ReviewEvent.extraction_id).where(ReviewEvent.extraction_id.is_not(None))
                )
                if e not in extraction_ids
            }
        )
        stuck = list(
            session.scalars(
                select(Extraction.id).where(
                    Extraction.status == "running", Extraction.started_at < now - STUCK_AFTER
                )
            )
        )
        waiting = list(
            session.scalars(
                select(Extraction.id).where(
                    Extraction.status == "queued", Extraction.created_at < now - LOST_AFTER
                )
            )
        )
        live = db.live_jobs(session) if stuck or waiting else set()
        stuck = [s for s in stuck if str(s) not in live]
        lost = [w for w in waiting if str(w) not in live]

    stored = set(blobs.iter_hashes())
    referenced = originals | pages
    report.checked = {
        "documents": len(originals),
        "page_images": len(pages),
        "blobs": len(stored),
        "extractions": len(extraction_ids),
    }
    for sha in sorted(stored - referenced):
        report.problems.append({"kind": "orphan_blob", "sha256": sha})
    for sha in sorted(referenced - stored):
        kind = "original" if sha in originals else "page_image"
        report.problems.append({"kind": "missing_blob", "sha256": sha, "of": kind})
    for sha in sorted(stored & referenced):
        try:
            data = blobs.read(sha)
        except FileNotFoundError:
            continue  # deleted since it was listed (its rows went first): nothing to check
        if hashlib.sha256(data).hexdigest() != sha:
            report.problems.append({"kind": "corrupt_blob", "sha256": sha})
    for temp in blobs.temp_files():
        try:
            age = time.time() - temp.stat().st_mtime
        except FileNotFoundError:
            continue  # its upload finished since it was listed
        if age > STALE_TEMP_SECONDS:
            report.problems.append({"kind": "stale_temp", "path": str(temp)})
    for extraction_id in stuck:
        report.problems.append({"kind": "stuck_extraction", "extraction_id": str(extraction_id)})
    for extraction_id in lost:
        report.problems.append({"kind": "lost_job", "extraction_id": str(extraction_id)})
    for extraction_id in dangling:
        report.problems.append({"kind": "dangling_events", "extraction_id": extraction_id})

    if repair:
        _repair(database_url, blobs, report)
    return report


def _repair(database_url: str, blobs: BlobStore, report: FsckReport) -> None:
    fixable = ("orphan_blob", "stale_temp", "stuck_extraction", "dangling_events")
    kept = []
    with db.session_scope(database_url) as session:
        for problem in [p for p in report.problems if p["kind"] in fixable]:
            kind = problem["kind"]
            if kind == "orphan_blob":
                # Listed without the lock: an upload or the worker may have been committing
                # its row. Removed only if, under the lock, nothing refers to it (ADR-0068).
                removed = remove_if_unreferenced(database_url, blobs, problem["sha256"])
                if not removed and blobs.exists(problem["sha256"]):
                    kept.append(problem)  # referenced after all: not a problem
                    continue
            elif kind == "stale_temp":
                from pathlib import Path

                Path(problem["path"]).unlink(missing_ok=True)
            elif kind == "stuck_extraction":
                session.execute(
                    update(Extraction)
                    .where(
                        Extraction.id == uuid.UUID(problem["extraction_id"]),
                        Extraction.status == "running",  # it may have finished meanwhile
                    )
                    .values(
                        status="failed",
                        error_code="stuck",
                        error_message="running with no live job (fsck)",
                        finished_at=dt.datetime.now(dt.UTC),
                    )
                )
            else:
                session.execute(text("SET LOCAL documind.purge = 'on'"))
                session.execute(
                    delete(ReviewEvent).where(
                        ReviewEvent.extraction_id == uuid.UUID(problem["extraction_id"])
                    )
                )
            report.repaired.append(problem)
    report.problems = [p for p in report.problems if p not in report.repaired and p not in kept]
    if kept:
        report.checked["orphans_now_referenced"] = len(kept)
