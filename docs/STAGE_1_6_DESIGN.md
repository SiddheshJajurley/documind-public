# Stage 1.6: API, database, worker, Compose, and the E12 queue spike

**Exit criterion (proposal, Phase 1):** upload → job → JSON over HTTP, and the kill-the-worker
test passes.

**Decisions this builds on:**
- **ADR-0001:** a modular monolith. The API and the worker are two processes from one package
  and one image, talking only through PostgreSQL and the blob store.
- **ADR-0009:** PostgreSQL 18, SQLAlchemy 2.1, Alembic, psycopg 3.
- **ADR-0010:** Procrastinate as the queue, *validated by E12*, with a hand-written
  `SKIP LOCKED` table as the fallback.
- **ADR-0011:** a content-addressed blob store.
- **ADR-0012:** FastAPI, a streaming upload limit, and RFC 9457 errors.
- **ADR-0022:** everything runs on CPU.

## Safety around the other project

Containers `other_postgres` (port 5433) and `other_catalog_db` (5442) belong to another
project and are never touched:
- The Compose file sets `name: documind`, so every container, network and volume is
  `documind-…` / `documind_…`.
- Every command passes `-p documind`. No `docker system prune`, no `docker volume prune`,
  no `down` without the project name.
- Ports bind to 127.0.0.1 only: PostgreSQL on **55432**, the API on **8077**. Neither
  collides with the other project.

## Verified facts about Procrastinate 3.10.0 (read from the installed source, 2026-10-22)

- **Heartbeats:** a worker writes a heartbeat every `update_heartbeat_interval` (default 10 s)
  to `procrastinate_workers`.
- **A killed worker's job stays `doing` forever.** Procrastinate does *not* re-queue it by
  itself. `JobManager.get_stalled_jobs(seconds_since_heartbeat=…)` finds jobs whose worker has
  gone silent, and `retry_job` puts them back. So **we** run a periodic task that does this.
  E12 must prove it works.
- **Sync tasks** run in a thread (`utils.sync_to_async`), so the event loop, including the
  heartbeat, keeps running during a CPU-bound task. E12 measures this rather than assuming it.
- **Sync deferring:** `PsycopgConnector` gives a sync connector for deferring from sync code
  (`get_sync_connector`), which the API uses.
- **Queueing locks** (`queueing_lock=…`): a second `todo` job with the same lock is refused
  with `AlreadyEnqueued`.
- **Windows:** async psycopg cannot use Windows' default event loop, and Procrastinate's signal
  handling is skipped there. Workers therefore run in Linux containers; a local Windows worker
  sets the selector event loop.

## Data model (PostgreSQL)

```
documents     id (uuid), sha256 (unique), media_type (sniffed), size_bytes,
              original_name (display only, never a path), created_at
extractions   id (uuid), document_id -> documents, config_sha256, status, action,
              result (jsonb), error_code, error_message, attempts, created_at,
              started_at, finished_at
              UNIQUE (document_id, config_sha256)
```

- **Status:** `queued → running → succeeded | rejected | failed`.
  - `rejected`: the input was refused (corrupt file); not retried.
  - `failed`: retries exhausted. The document then needs a person or a fix.
- **Idempotency, three layers:**
  1. **Same file, same settings:** the same document (sha256) and the same `config_sha256` give
     the same extraction row. Uploading twice returns the existing result; nothing new is
     computed.
  2. **Queueing lock** `extraction:<id>`: an extraction can never be queued twice at once.
  3. **At-least-once delivery:** a job whose worker died runs again. The task *overwrites* its
     own extraction row. Running twice gives one row and one result, never two. `attempts`
     counts the runs, so E12 can see the re-run.
- **Migrations:**
  - Alembic owns `documents` and `extractions` (up *and* down are tested).
  - Procrastinate's own schema is applied by `python -m documind admin migrate`, which first
    checks whether it is already there. It is not mixed into Alembic: it has its own versioned
    SQL.

## Blob store (ADR-0011)

`var/blobs/<aa>/<bb>/<sha256>`, content-addressed:
- **Writes are atomic:** a temporary file, then `os.replace`.
- **Duplicates are free:** the same bytes always land at the same path.
- **The original filename is never used for storage** (OWASP file-upload advice). It is kept
  only for display.
- **Interface:** `put_bytes`, `open`, `exists`, `delete`, `path`. An S3 version can be added
  later without changing callers.

## Queue and worker

- **`process_document(extraction_id)`**: a sync task. It loads the blob, runs
  `pipeline.process.process_bytes` (the same code as the CLI and the evaluation harness), and
  writes the result.
  - **Input rejected:** status `rejected`, with the code. Not retried.
  - **Unexpected error or OCR engine missing:** retried up to 3 times with a growing wait,
    then `failed`.
- **`retry_stalled_jobs`**: a periodic task, every minute. It re-queues jobs whose worker has
  sent no heartbeat for 30 s (heartbeat every 5 s).
- **The worker** (`python -m documind worker`) has one OCR engine per process (Tesseract is
  installed in the image), concurrency 1, and queue `extraction`.

## HTTP API (FastAPI)

| Method | Path | What |
|---|---|---|
| `POST` | `/v1/documents` | Multipart upload. Streamed with a size cap (20 MB → 413). Type sniffed from the magic bytes, not the name or `Content-Type` (PDF, JPEG, PNG; else 415). Stored, deduplicated, queued. **202** with `Location: /v1/extractions/{id}` |
| `GET` | `/v1/extractions/{id}` | Status, attempts, and when finished the full extraction JSON (`receipt/0.3.0`) |
| `GET` | `/v1/documents/{id}` | Document metadata and its extractions |
| `GET` | `/healthz` | Database reachable, queue schema present |

- **Errors** are `application/problem+json` (RFC 9457): `type`, `title`, `status`, `detail`, and
  our `code` (`upload_too_large`, `unsupported_media_type`, `not_found`, …).
- **No authentication yet.** The API binds to 127.0.0.1 only. Authentication comes with the
  review UI (Phase 4); until then it must not be exposed beyond this laptop.
- **Settings** are the deployment's extraction settings (date order, required fields…), from
  environment variables, and are part of `config_sha256`.

## Compose

| Service | Image | What |
|---|---|---|
| `db` | `postgres:18` | Volume `documind_pgdata`; 127.0.0.1:55432 |
| `migrate` | app image | One-shot: Alembic upgrade plus the Procrastinate schema |
| `api` | app image | `uvicorn`; 127.0.0.1:8077 |
| `worker` | app image | `python -m documind worker`; scale with `--scale worker=2` |

- **App image** (`docker/app.Dockerfile`): Ubuntu 26.04, Tesseract 5.5.0 (`eng`, `osd`), and
  Python 3.12 via uv, from the locked `uv.lock`. CPU only.
- **The blob volume** `documind_blobs` is shared by `api` and `worker`.

## E12: the queue spike (ADR-0010's validating experiment)

Run against the Compose stack, end to end over HTTP:
1. **Upload 50 bench-v0 dev documents through the API,** with 2 workers: 20 text PDFs, 15
   scans and 15 photos, so jobs take from 0.1 to about 10 s.
2. **Kill one worker mid-job** with `docker kill` (SIGKILL: no clean shutdown) while it is
   processing a slow OCR job. Leave it dead.
3. **Measure:**
   - all 50 extractions end `succeeded` (or `rejected` / `failed` with a reason): **none lost**;
   - each extraction has exactly one result row, even the killed one: **none done twice in
     the output** (its `attempts` is 2, showing the re-run);
   - the time from the kill to the job being re-queued;
   - results identical to the evaluation harness's on the same files.
4. **Duplicate enqueue:** uploading the same file again returns the same extraction, and
   deferring an already-queued extraction is refused by the queueing lock.
5. **Heartbeat under CPU load:** while a worker runs a CPU-bound job, its `last_heartbeat`
   keeps advancing (sampled every second).

**If E12 fails,** for example stalled jobs are never retried or the heartbeat stalls, ADR-0010's
fallback applies: our own `SKIP LOCKED` table.

## Tests

- **Unit** (no database): the blob store, problem responses, upload sniffing and size limits,
  the task's state handling with a fake.
- **Integration** (marker `db`, against the Compose database on 55432, in its own database
  `documind_test`): Alembic up and down; repositories; deduplication; the API end to end with
  a worker running in the test process.
- **E12** is an experiment with a README, not a unit test: it needs Docker and takes minutes.

## Outcome (implemented 2026-10-22)

Built as designed: `config.py`, `storage/{blobs,models,db,migrate}.py` plus the Alembic revision
0001, `jobs/tasks.py`, `api/app.py`, `docker/app.Dockerfile`, `compose.yaml`, and the CLI commands
`worker`, `api` and `admin migrate`.

- **Exit criterion met:** upload → job → JSON over HTTP works, and the kill-the-worker test
  passes (E12: 50/50, none lost or duplicated).
- **One change from the design, found by E12:** the stalled-job retrier now has priority 100.
  In the same queue at the default priority it waited 138 s behind about 40 jobs; with priority
  it runs after the current job, and the re-queue took 34 s.
- **Tests:** 14 new ones (blob store; migrations down and up; the API with deduplication;
  running a job twice leaves one result; rejected input; RFC 9457 errors) against a separate
  `documind_test` database. 273 tests pass in total.
- **Open:**
  - no authentication yet (the API binds to 127.0.0.1);
  - a frozen (not dead) worker keeps its job, so a job time limit is needed;
  - Starlette warns that its test client will move from `httpx` to `httpx2`.
