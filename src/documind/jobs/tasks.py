"""The job queue (Procrastinate on PostgreSQL, ADR-0010) and its tasks.
Design: docs/STAGE_1_6_DESIGN.md, queue and worker.

**process_document(extraction_id)**: load the document's bytes from the blob store, run the
same pipeline as the CLI and the evaluation harness, and write the result onto the extraction
row. Delivery is at-least-once: if a worker dies mid-job, the job runs again and overwrites the
same row, so there is still one result. `attempts` counts every run. **Except** once a person
has started reviewing the row (`review_status` set): then a job that comes back does nothing and
returns "reviewed" (audit F-01): a reviewed or approved reading is never replaced.
- input rejected (corrupt file...): status `rejected`, not retried;
- any other error (including no OCR engine): retried MAX_RETRIES times, then `failed`.

**Poison pills** (docs/SANDBOX_DESIGN.md): files are parsed in a sandbox child process, so a
file that hangs or crashes the parser is rejected and the worker lives on. And whatever kills a
worker, an extraction already started MAX_RUNS times is failed (`too_many_attempts`) instead of
being run again, so one file can never keep workers crashing in a loop.

**retry_stalled_jobs**: Procrastinate records worker heartbeats but does not re-queue the job
of a worker that died (checked in its 3.10 source). This periodic task does: every minute it
re-queues `doing` jobs whose worker sent no heartbeat for STALLED_AFTER seconds. It has a high
priority, so it runs as soon as the current job ends, not behind the whole queue; the re-queued
job keeps its old (low) id, so it is fetched next.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid

from procrastinate import JobContext, RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import select

from documind.config import AppConfig
from documind.fingerprint import fingerprint_sha256
from documind.jobs.queue import CONFIG, PROCESS_DOCUMENT, QUEUE, job_app, queue_document
from documind.pipeline.finalize import finalize
from documind.pipeline.process import InputRejected, LazyEngine, ProcessResult, process_all
from documind.sandbox import Sandbox
from documind.storage import db
from documind.storage.blobs import BlobStore
from documind.storage.lifecycle import remove_if_unreferenced
from documind.storage.models import Extraction

logger = logging.getLogger(__name__)
MAX_RETRIES = 2  # so at most 3 runs
MAX_RUNS = 3  # runs of one extraction, counting re-queues after a dead worker
HEARTBEAT_EVERY = 5.0  # seconds
STALLED_AFTER = 30.0  # seconds without a heartbeat: the worker is presumed dead
RETRIER_PRIORITY = 100  # jobs are fetched by priority first (extraction jobs: the default, 0)

# One OCR engine per worker process, started on the first job that needs OCR, and one parser
# sandbox (a child process, started on the first job).
ENGINE = LazyEngine()
SANDBOX = Sandbox()


@job_app.task(
    name=PROCESS_DOCUMENT,
    queue=QUEUE,
    pass_context=True,
    retry=RetryStrategy(max_attempts=MAX_RETRIES, exponential_wait=3),
)
def process_document(context: JobContext, extraction_id: str) -> str:
    final_try = context.job.attempts >= MAX_RETRIES
    run_extraction(uuid.UUID(extraction_id), CONFIG, final_try)
    return extraction_id


def run_extraction(extraction_id: uuid.UUID, config: AppConfig, final_try: bool = True) -> str:
    """One run of an extraction job. Returns the status written. Raises (so the queue retries)
    only for an unexpected error on a non-final try. An error at any step, storing the result
    included, ends the run: the row never stays `running` behind it (audit F-13)."""
    started = time.perf_counter()
    context = {"extraction_id": str(extraction_id)}
    with db.session_scope(config.database_url) as session:
        extraction = db.start_attempt(session, extraction_id)
        if extraction is None:  # the document was deleted while the job waited (Stage 4.3)
            logger.info(
                "extraction skipped: document deleted", extra=context | {"status": "deleted"}
            )
            return "deleted"
        if extraction.review_status is not None:
            logger.warning(
                "extraction not run again: a person has reviewed it",
                extra=context | {"status": "reviewed"},
            )
            return "reviewed"
        sha256 = extraction.document.sha256
        first = extraction
    if first.attempts > MAX_RUNS:
        logger.error(
            "extraction %s: run %d, over %d: failed, not run",
            extraction_id,
            first.attempts,
            MAX_RUNS,
        )
        _end(
            config,
            extraction_id,
            "failed",
            "too_many_attempts",
            f"started {first.attempts} times; a worker probably died on this file",
        )
        return "failed"
    try:
        try:
            data = BlobStore(config.blob_dir).read(sha256)
        except FileNotFoundError:
            if not _exists(config, extraction_id):
                return "deleted"  # deleted between the start and the read
            raise
        results, record = _read(config, first, data, context)
        written = _store(config, first, results, record)
    except InputRejected as e:
        _end(config, extraction_id, "rejected", e.code, str(e))
        logger.info(
            "extraction rejected",
            extra=context | {"status": "rejected", "code": e.code, "seconds": _since(started)},
        )
        return "rejected"
    except Exception as e:
        logger.exception("extraction %s failed (final try: %s)", extraction_id, final_try)
        status = "failed" if final_try else "queued"
        _end(config, extraction_id, status, type(e).__name__, str(e)[:2000])
        if final_try:
            return "failed"
        raise
    if not written:
        status = "reviewed" if _exists(config, extraction_id) else "deleted"
        logger.info(
            "extraction discarded: "
            + ("a person reviewed it meanwhile" if status == "reviewed" else "document deleted"),
            extra=context | {"status": status},
        )
        return status
    decision = results[0].extraction.decision
    logger.info(
        "extraction succeeded",
        extra=context
        | {
            "status": "succeeded",
            "action": decision.action,
            "path": results[0].path,
            "reasons": len(decision.reasons),
            "count": len(results),
            "attempts": first.attempts,
            "seconds": _since(started),
        },
    )
    return "succeeded"


def _end(config: AppConfig, extraction_id: uuid.UUID, status: str, code: str, message: str) -> None:
    """The run ends without a result."""
    with db.session_scope(config.database_url) as session:
        db.finish(session, extraction_id, status, error_code=code, error_message=message)


def _read(
    config: AppConfig, first: Extraction, data: bytes, context: dict
) -> tuple[list[ProcessResult], dict]:
    """Every document in the file, with its final decision, and what this worker runs with
    (ADR-0069). The record keys nothing here; it is stored with the result, and a difference from
    the upload's is reported, never hidden."""
    record = config.fingerprint()
    if fingerprint_sha256(record) != first.config_sha256:
        logger.warning(
            "extraction fingerprint differs from the upload's: the code, a model, engine or "
            "learned file changed since, or the LLM server could not be asked",
            extra=context | {"status": "fingerprint_mismatch"},
        )
    results = process_all(
        data, settings=config.extraction, engine=ENGINE, reread=config.reread, sandbox=SANDBOX
    )
    # ADR-0064: what people have confirmed about suppliers checks names and numbers. Then the
    # checks an approval has to pass (ADR-0075).
    with db.session_scope(config.database_url) as session:
        memory = db.supplier_memory(session, exclude_document=first.document_id)
    return finalize(results, memory), record


def _store(
    config: AppConfig, first: Extraction, results: list[ProcessResult], record: dict
) -> bool:
    """The results and their page images, together. False when the row was deleted, or put under
    review, while the file was processed: then nothing is kept."""
    blobs = BlobStore(config.blob_dir)
    # Page images are rendered here, but stored inside the transaction that commits the rows
    # pointing to them, under each one's lock: no deletion or fsck can remove one in between.
    parts = [(r, r.to_dict(), r.page_png()) for r in results]  # (result, output, PNG) per part
    page_shas = sorted({hashlib.sha256(png).hexdigest() for _, _, png in parts if png})
    with db.session_scope(config.database_url) as session:
        for sha in page_shas:  # always in the same order, so two workers cannot deadlock
            db.lock_content(session, sha)
        stored = [(r, out, blobs.put_bytes(png) if png else None) for r, out, png in parts]
        result, output, page_sha = stored[0]
        written = db.finish(
            session,
            first.id,
            "succeeded",
            action=output["decision"]["action"],
            result=output,
            page_image_sha256=page_sha,
            part_info={
                "parts": result.parts,
                "page_from": result.page_from,
                "page_to": result.page_to,
            },
            fingerprint=record,
        )
        if written:
            # Stage 6.1: the other documents of the same file, as their own extractions.
            for other, other_output, other_sha in stored[1:]:
                db.save_part(
                    session,
                    first,
                    other.part,
                    other.parts,
                    other.page_from,
                    other.page_to,
                    other_output["decision"]["action"],
                    other_output,
                    other_sha,
                    record,
                )
    if not written:
        # Take back every page image just stored, unless something else uses it (ADR-0068). A
        # crash here leaves orphans for fsck.
        for sha in page_shas:
            remove_if_unreferenced(config.database_url, blobs, sha)
    return written


@job_app.periodic(cron="* * * * *", periodic_id="retry_stalled")
@job_app.task(
    name="retry_stalled_jobs",
    queue=QUEUE,
    queueing_lock="retry_stalled",
    pass_context=True,
    # Ahead of every extraction job: in E12 it waited 138 s behind ~40 of them.
    priority=RETRIER_PRIORITY,
)
async def retry_stalled_jobs(context: JobContext, timestamp: int) -> int:
    stalled = await context.app.job_manager.get_stalled_jobs(seconds_since_heartbeat=STALLED_AFTER)
    for job in stalled:
        logger.warning("re-queueing job %s (%s): its worker stopped", job.id, job.task_name)
        await context.app.job_manager.retry_job(job)
    return len(list(stalled))


@job_app.periodic(cron="30 3 * * *", periodic_id="retention")
@job_app.task(name="purge_old_documents", queue=QUEUE, queueing_lock="retention")
def purge_old_documents(timestamp: int) -> int:
    """Retention (Stage 4.3): every night, documents older than DOCUMIND_RETENTION_DAYS. Also
    removes expired sign-in sessions (Stage 6.4)."""
    if CONFIG.auth == "accounts":
        from documind.accounts import purge_sessions

        purge_sessions(CONFIG.database_url)
    if not CONFIG.retention_days:
        return 0
    from documind.storage.lifecycle import purge_older_than

    deleted = purge_older_than(
        CONFIG.database_url, BlobStore(CONFIG.blob_dir), CONFIG.retention_days
    )
    logger.info(
        "retention: %d documents older than %d days deleted", len(deleted), CONFIG.retention_days
    )
    return len(deleted)


def reprocess(config: AppConfig, document_ids: list[uuid.UUID] | None = None, defer=None) -> dict:
    """After a configuration change (OCR setup, date order, LLM mode...): a new extraction with
    the current settings for each document (all, or the ones given), queued. Earlier extractions
    and their reviews stay as they are: history, not overwritten. Documents already done with the
    current settings are skipped."""
    from documind.storage.models import Document

    record = config.fingerprint()  # once: every document gets the same one (ADR-0069)
    with db.session_scope(config.database_url) as session:
        ids = document_ids or list(session.scalars(select(Document.id)))
        created = []
        for document_id in ids:
            extraction, new = db.get_or_create_extraction(
                session, document_id, fingerprint_sha256(record), record
            )
            if new:
                created.append(extraction.id)
    _defer_all(created, defer)
    logger.info("reprocess queued", extra={"count": len(created)})
    return {"documents": len(ids), "queued": len(created)}


def requeue(config: AppConfig, extraction_ids: list[uuid.UUID] | None = None, defer=None) -> dict:
    """Run extractions again that ended without a result: `failed`, or `queued`/`running` with no
    job behind them (audit F-13: a job that was never queued, a worker that died). The ones
    given, or every one. Their run count starts again, since a person asked. Anything with a
    result, under review, rejected (the file itself is bad) or with a live job is left alone and
    reported with the reason."""
    with db.session_scope(config.database_url) as session:
        query = select(Extraction).order_by(Extraction.created_at).with_for_update()
        if extraction_ids:
            query = query.where(Extraction.id.in_(extraction_ids))
        else:
            query = query.where(Extraction.status.in_(("failed", "queued", "running")))
        rows = list(session.scalars(query))
        live = db.live_jobs(session)
        again, skipped = [], {}
        for row in rows:
            if row.review_status is not None:
                skipped[str(row.id)] = "reviewed"
            elif row.status not in ("failed", "queued", "running"):
                skipped[str(row.id)] = row.status
            elif str(row.id) in live:
                skipped[str(row.id)] = "job_waiting_or_running"
            else:
                row.status, row.attempts = "queued", 0
                row.error_code = row.error_message = row.started_at = row.finished_at = None
                again.append(row.id)
    for missing in {str(i) for i in extraction_ids or ()} - {str(r.id) for r in rows}:
        skipped[missing] = "not_found"
    _defer_all(again, defer)
    logger.info("requeued", extra={"count": len(again)})
    return {"queued": [str(i) for i in again], "skipped": skipped}


def _defer_all(extraction_ids: list[uuid.UUID], defer=None) -> None:
    if defer is not None:
        for extraction_id in extraction_ids:
            defer(extraction_id)
        return
    with job_app.open():
        for extraction_id in extraction_ids:
            try:
                queue_document(extraction_id)
            except AlreadyEnqueued:
                pass  # a job for it is waiting already


def _since(started: float) -> float:
    return round(time.perf_counter() - started, 2)


def _exists(config: AppConfig, extraction_id: uuid.UUID) -> bool:
    with db.session_scope(config.database_url) as session:
        return session.get(Extraction, extraction_id) is not None


def run_worker(concurrency: int = 1) -> None:
    """`python -m documind worker`. On Windows, async psycopg needs the selector event loop."""
    import asyncio
    import sys

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        job_app.run_worker(
            queues=[QUEUE],
            concurrency=concurrency,
            update_heartbeat_interval=HEARTBEAT_EVERY,
            stalled_worker_timeout=STALLED_AFTER,
        )
    finally:
        ENGINE.close()
        SANDBOX.close()
