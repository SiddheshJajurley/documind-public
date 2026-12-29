# Phase 4 design: human review, thresholds, hardening

**Status:** in progress. **4.1 done (2026-10-26, ADR-0034):** corrections, approve/reject,
optimistic locking (409), append-only audit, API key, corrections export; a full review session
checked in the browser. **4.3 done (ADR-0035):** complete deletion with a tombstone, retention,
`fsck` with repair, a live chaos test (`scripts/chaos_check.py`). **4.4 done (ADR-0036):** `/metrics`,
JSON logs with a redaction test, `admin reprocess`, runbooks with a verified backup and restore.
**4.5 done (E29):** 9.2 documents/min with 1 worker, 18.2 with 2; under 0.9 GB per worker.
**4.2 done (ADR-0037):** threshold 0.925 chosen on dev (97.5% of fields kept, 0.45% wrong);
the frozen test run once: micro F1 0.985, 0 accepted with a wrong field, ECE 0.005.
**Phase 4 complete (2026-10-27).**

### What Phase 4 still does not make production-ready (roadmap section J)

- Accounts and roles (reviewers are typed names; one static API key), TLS, the API reachable only
  on 127.0.0.1.
- Backups are a verified procedure, not a schedule; nothing is copied off the machine.
- No security review or penetration test; the parser sandbox is a robustness boundary, not a
  security one (no seccomp, same user).
- Synthetic documents only: every number above is on our generators. Real documents, in volume,
  are the next real test (a bench-v1 with real files).
- One laptop: capacity measured at 18 documents/min with 2 workers (E29).

Phase 4 turns DocuMind from "a system that extracts and says *review this*" into one where a
person can actually **do** the review, every change is recorded, and the service can be run,
watched, cleaned up and trusted. Five stages (roadmap section J); the order below differs from the
roadmap's numbering on purpose.

## Where we start

| Thing | Today |
|---|---|
| Review page | Read-only: page image, boxes, pop-outs, reasons. No way to fix a value |
| Database | `documents`, `extractions` (status, result JSON, page image). No corrections, no history |
| API | Upload, list, read, page image. No write endpoints after upload |
| Confidence | Calibrated `confidence` per field (E24), **reported but not used** in the decision |
| Frozen test split | `bench-v0-test` (60 documents) exists and has **never been opened** |
| Operations | No deletion, no retention, no metrics, no runbooks; logs are plain text |

## The order, and why

1. **4.1 Review editing + audit** (the biggest piece; what you will use every day).
2. **4.3 Data lifecycle:** deletion, retention, `fsck`.
3. **4.4 Observability:** metrics, structured logs with redaction, runbooks.
4. **4.5 Load test:** throughput and memory on this laptop.
5. **4.2 Thresholds and the frozen test, last.** The test split may be run **once**, on the
   finished system: after it, no more tuning, or the number stops meaning anything. Everything
   that can change a decision must be done first.

## 4.1 Review editing, corrections, audit

**What you get:** on the review page, each field has ✓ (confirm), ✎ (correct) and the document
has **Approve** / **Reject**. The rules re-run as you type, so you see "subtotal + tax = total"
turn green when you fix a digit.

**Data (migration 0003):**
- `extractions` gains `version` (for optimistic locking) and `review_status`
  (`pending` → `approved` / `rejected`; `not_needed` for accepted documents).
- New table **`review_events`**, append-only (a database trigger refuses UPDATE and DELETE):
  who (`reviewer`, a name typed once in the page, no accounts yet), when, which extraction and
  version, what (`confirm_field`, `correct_field`, `approve`, `reject`), the field, the old and
  new value, a note.
- The **effective result** (values after review) is stored next to the machine result, never
  overwriting it: you can always see what the machine said and what the person changed.

**API:**
- `PATCH /v1/extractions/{id}/fields/{name}` with `{value, expected_version, reviewer, note}`:
  the value is type-checked (money as a decimal string, ISO dates), the rules re-run on the
  effective values, the version goes up. **A stale `expected_version` returns 409 Conflict**
  (two people, or two tabs, editing the same document: the second must reload, nothing is lost).
- `POST /v1/extractions/{id}/approve` and `/reject`: approve requires the required fields
  present and every failed rule either fixed or explicitly overridden with a note.
- `GET /v1/extractions/{id}/events`: the audit trail.
- **A static API key** (`DOCUMIND_API_KEY`, the proposal's v1 plan) for the write endpoints, since
  edits and deletes arrive now; still bound to 127.0.0.1. Real accounts and TLS stay in Phase 6.

**Output:** each field gains its review state (`not_required`, `required`, `confirmed`,
`corrected`, proposal E.2) and the effective value: schemas **1.1.0** (only optional keys added,
a minor version under ADR-0013).

**Corrections are data:** an export (`documind admin export-corrections`) of approved documents
with their corrected values, the labels Phase 5 needs to fine-tune the LLM and refit the
calibrator.

**Exit test:** a full review session in the browser (open, fix a value, see the rules pass,
approve, see the audit trail), and the concurrency test: two edits on the same version, the second
gets 409.

## 4.3 Data lifecycle

- **Delete** (`DELETE /v1/documents/{id}`): the rows (cascade), the original file and the page
  image from the blob store (unless another document shares the same bytes), and the queued job.
  The audit keeps a tombstone (`document_deleted`, the hash, when, who) but no content.
- **Retention:** `DOCUMIND_RETENTION_DAYS` (off by default): a daily task deletes documents older
  than that, the same way.
- **`python -m documind admin fsck`:** blobs without a row, rows without a blob, hashes that do not
  match their content, extractions stuck in `running`. Read-only by default; `--repair` removes
  orphans.
- **Exit test:** delete a document and prove nothing is left (database and disk); kill a worker
  mid-job and delete a document mid-processing, then `fsck` is clean.

## 4.4 Observability

- **`GET /metrics`** (Prometheus text format, written by hand, no new dependency): documents by
  status and decision, review reasons, processing seconds by path (histogram), queue depth,
  reviews done, LLM calls and seconds.
- **Structured JSON logs** with **redaction**: field values, file names and OCR text never reach
  the logs; only ids, hashes, codes and timings.
- **Exit test:** process a document whose values are known, capture every log line, assert none of
  the values or the file name appears.
- **Runbooks** (`docs/runbooks/`): backup and restore (PostgreSQL + blobs), deleting a person's
  documents, reprocessing after a configuration change, the LLM service, a stuck queue.

## 4.5 Load test

A batch of about 200 mixed documents (text PDFs, scans, photos) through the running stack with 1
and 2 workers: documents per minute, median and 95th-percentile time, peak memory per container
(`docker stats`), with the hardware named (i5-1335U, 16 GB). Expect OCR to dominate.

## 4.2 Thresholds and the frozen test (E07), last

- **Use the calibrated confidence:** a field below a threshold gets `low_field_confidence`. The
  threshold is chosen **on dev only** (E24's data: the highest coverage at which the error rate
  among kept fields stays under a target you approve, proposed 0.5%).
- **Then the one frozen test run:** `eval run --final` on bench-v0-test (60 documents never seen):
  field F1, accepted with a wrong field (with the rule-of-three upper bound), ECE and the
  risk-coverage curve on test. Logged in `var/eval-runs.log`. The numbers are reported as they
  come, good or bad.
- After it, the test split is "spent" for this version; a bench-v1 would be needed for honest
  numbers on later changes.

## What Phase 4 still does not do (roadmap)

Accounts and roles, TLS, off-machine backups, a security review, real document volumes: Phase 6.
The report at the end of Phase 4 lists these explicitly.

## What I need from you

- Go-ahead on the order (frozen test last).
- The error target for the confidence threshold: **0.5%** of auto-accepted fields wrong
  (proposed), or another number.
