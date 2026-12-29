# ADR-0035: Documents can be deleted completely, retention is optional, and fsck checks the store

- **Status:** Accepted (your decision, 2026-10-26: "continue with Stage 4.3 ... as designed")
- **Date:** 2026-10-26

## Context

Nothing could be deleted: not a wrongly uploaded file, not a person's documents on request. The
blob store and the database could drift apart without anyone noticing (a crash between writing a
file and its row, a job finishing after its document was removed).

## Decision

- **Delete** (`DELETE /v1/documents/{id}?by=&reason=`, `documind admin delete`): in one
  transaction the document, its extractions and their review events (the append-only trigger
  allows it only there, `documind.purge = on`); then the original file and its page images. What
  remains is a **tombstone** in the audit: `document_deleted`, the file's hash, who, when, why.
- **Jobs and deletion:** a queued job of a deleted document finds no row and stops (`deleted`); a
  job finishing after the deletion removes the page image it just stored.
- **Retention:** `DOCUMIND_RETENTION_DAYS` (off by default); a nightly task (03:30) deletes older
  documents the same way. `documind admin purge --older-than N` does it by hand.
- **fsck** (`documind admin fsck [--repair]`): orphan files, missing files, files whose bytes no
  longer match their hash, stale half-written uploads, extractions stuck `running` with no live
  job, review events of vanished extractions. `--repair` fixes what can be fixed safely; a missing
  or corrupt original is reported for a person.

## Consequences

- Tested: deletion leaves only the tombstone (database and disk), a job for a deleted document
  does nothing, deletion mid-processing leaves no page image, fsck finds four kinds of deliberate
  damage and repairs three (the fourth needs a person), retention deletes only old documents.
- **First run on the live stack** found 44 orphaned originals (31 PDFs, 13 photos) left by the
  Stage 1.6 queue experiment, which had reset the tables but not the files; repaired.
- The tombstone keeps the file's hash: proof of what was deleted, but a pseudonymous identifier.
- **Found by the chaos test:** `docker kill` is a deliberate stop, after which Docker does *not*
  restart a container, so the first chaos run left the worker down. A real crash restarts it. The
  worker now runs under an init process (`init: true`), and the chaos test kills the worker
  *process*, as an out-of-memory kill would.
