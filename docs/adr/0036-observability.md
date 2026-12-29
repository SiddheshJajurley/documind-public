# ADR-0036: Metrics from the database, JSON logs that never carry document content, verified runbooks

- **Status:** Accepted (your decision, 2026-10-26: "continue with Stage 4.4 ... as designed")
- **Date:** 2026-10-26

## Context

The service printed plain text logs from several libraries (RapidOCR's coloured lines, uvicorn's
access log with full URLs, including a deletion's `?by=<name>&reason=<why>`), had no metrics, and no
written procedures.

## Decision

- **Metrics** (`GET /metrics`, Prometheus text, written by hand): documents, extractions by status,
  machine decisions, review status, review reason codes, review actions, processing seconds per
  reading path (histogram), LLM calls and seconds, queue jobs by task and status. **Computed from
  the database at scrape time**, so the API and the worker share no counters and a restart loses
  nothing. Counts and codes only.
- **Logs** (`documind/logs.py`): one JSON object per line; context only from an allowlist (ids,
  status, action, path, seconds, codes); exceptions as type and stack frames, **never their
  message** (an error can quote the document); URLs without their query string; third-party
  loggers routed through the same formatter. Job lifecycle lines (succeeded / rejected / deleted,
  with seconds and decision).
- **Redaction test:** process, review and delete a document whose values are known, plus an
  exception quoting the supplier and an access line with a name in the query; no value, file name,
  reviewer name, note or reason may appear in any line.
- **Reprocessing** (`admin reprocess`): after a settings change, new extractions with the current
  settings are queued; old ones and their reviews stay as history.
- **Runbooks** (`docs/runbooks/`): operations (health, metrics, logs, stuck queue, reprocessing,
  the LLM), backup and restore, deletion and fsck.

## Consequences

- The backup and restore procedure was **run**: dump and files restored into a scratch database
  and volume, same counts, `fsck` clean on the copy. Running it found a hazard in the first
  draft: in Windows PowerShell 5.1, `pg_dump ... > file` turns the binary dump into UTF-16 and
  corrupts it; the runbook now dumps inside the container and copies the file out.
- Debugging a document from logs alone is no longer possible by design: use the extraction id from
  the log line to open it in the review page.
