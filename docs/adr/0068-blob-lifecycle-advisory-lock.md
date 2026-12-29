# ADR-0068: Files and the rows that point to them are kept in step by a per-content database lock

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-11-14

## Context

An external code audit asked whether uploads, deletions and fsck could race. The blob store is
a directory of files named by their sha256 (ADR-0011); it has no transactions. On `main`:

- the upload wrote the file, then committed its `documents` row in a separate transaction;
- deletion committed the row deletion, then deleted the files;
- `fsck --repair` deleted "orphans" from a listing made earlier, without looking again;
- the worker wrote page images, then committed the result that points to them.

Five races were reproduced with tests (`tests/integration/test_blob_lifecycle_db.py`, run
against `main`: 5 of 9 fail): an upload of the same bytes during a deletion leaves a new row
pointing to a deleted file; fsck repair deletes the file of an upload, or the page image of a
result, that is about to commit; deleting a document whose bytes are also another extraction's
page image deletes that shared file; and a file the store refuses to delete makes the deletion
fail after its rows were already gone.

## Alternatives

| Option | For | Against |
|---|---|---|
| A Python lock per hash | Simple | One process only: the API and the worker are separate processes and containers |
| Reference counts in a table | Explicit | A new table and migration; counts drift after crashes; still needs locking |
| Delete files inside the deleting transaction | One step | A failed commit then leaves rows pointing to deleted files |
| **A PostgreSQL advisory lock per content hash, and "remove only if unreferenced, under the lock"** | Shared by every process that shares the database; transaction-scoped, so a crash releases it; no schema change | Each removal is its own short transaction |

## Decision

`storage.db.lock_content(session, sha256)` takes `pg_advisory_xact_lock` for the hash (class key
"DMBL", so it cannot meet another user's locks). Two rules:

1. A file is written under its lock, in the transaction that commits the row pointing to it:
   `lifecycle.store_original` for uploads; the worker for page images (locks taken in sorted
   order, so two workers cannot deadlock).
2. A file is removed only by `lifecycle.remove_if_unreferenced`: its own transaction, the lock,
   then a check that no `documents.sha256` or `extractions.page_image_sha256` refers to it.
   Deletion, fsck repair and the worker's clean-up all use it.

A file the store refuses to delete is logged (hash and error class, no content) and counted in
`Deleted.blobs_failed`; the deletion stands and fsck removes the file later. fsck tolerates a
file deleted while it scans. The upload's storage step runs off the event loop.

## Consequences

- No committed row can point to a missing file; a referenced file is never removed. A crash can
  only leave an orphan file, which fsck removes by the same rule.
- Correct only while every process shares one PostgreSQL, which is the deployment (ADR-0042).
  An S3 store with several databases would need another mechanism.
- `extractions.page_image_sha256` has no index; each reference check scans that table. Fine at
  this scale; an index is a follow-up (it needs a migration).

## Verified by

The 9 tests in `test_blob_lifecycle_db.py` (5 fail on `main`, all pass here, three runs in a
row), and the existing API tests.

## Reconsider when

The blob store moves off the local disk, or processes stop sharing one database.
