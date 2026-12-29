# ADR-0011: Content-addressed local filesystem for blobs; no MinIO

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

We store original uploads (immutable evidence), page renders, OCR JSON and other intermediate
artifacts. A single machine, a single user.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Local filesystem behind a `BlobStore` interface. Originals keyed by sha256; derived artifacts under `derived/<document_id>/<run_id>/`. Atomic writes (temporary file, then rename).** | Simplest; fast; easy to inspect; deletion by prefix | One machine only; backups are our job |
| MinIO (S3-compatible) | S3 API locally | The community repository was **archived on 2026-04-25** and is no longer maintained; community binaries stopped in Oct 2025; AGPL-3.0 [INF-25] |
| Blobs inside PostgreSQL (`bytea`) | One store; transactional | Bloats the database and backups; awkward for large renders |
| A cloud S3 bucket | Durable | Sends private documents off the machine; needs an account; violates local-first |

## Decision

A local filesystem `BlobStore`. The interface is kept narrow (`put_file`, `open`, `delete`,
`exists`, `list_prefix`) so an S3 implementation can be added later without changing callers.

## Rationale

- Content addressing gives free deduplication and idempotent writes.
- Prefix-by-document makes deletion complete and checkable (`fsck`).
- MinIO's maintenance status rules it out as a default.

## Consequences

- The Compose file mounts `var/storage` as a volume. Backups must cover it *and* the database
  together (Phase 4 runbook).
- On Windows without WSL, paths and atomic `os.replace` semantics must be tested (they are
  supported, but file locking differs).

## Verified facts relied on

INF-25.

## Reconsider when

Deployment spans more than one machine (Phase 6), or storage outgrows one disk. At that point,
re-research the S3-compatible options available then.

## Validating experiment

- Phase 1.6 tests: a concurrent `put_file` of the same content.
- A crash between the blob write and the database commit leaves an orphan that `fsck` detects.
- Deleting a document removes every blob under its prefix.
