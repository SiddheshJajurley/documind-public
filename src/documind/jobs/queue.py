"""The job queue, without the jobs (ADR-0076). The API only puts a document in the queue, so it
names the task instead of importing it: `jobs/tasks.py` brings the OCR and image code with it, and
only the worker (which finds it through `import_paths`) needs that."""

from __future__ import annotations

import uuid

import procrastinate

from documind.config import AppConfig

CONFIG = AppConfig.from_env()
QUEUE = "extraction"
PROCESS_DOCUMENT = "process_document"

job_app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=CONFIG.conninfo),
    import_paths=["documind.jobs.tasks"],
)


def queueing_lock(extraction_id: uuid.UUID | str) -> str:
    return f"extraction:{extraction_id}"


def queue_document(extraction_id: uuid.UUID) -> None:
    """Raises AlreadyEnqueued when a job for this extraction is waiting already."""
    job_app.configure_task(
        PROCESS_DOCUMENT, queue=QUEUE, queueing_lock=queueing_lock(extraction_id)
    ).defer(extraction_id=str(extraction_id))
