# ADR-0009: PostgreSQL 18 as the database from Phase 1.6

- **Status:** Accepted on 2026-10-21 (decision M-5 approved), conditional on assumption A-2. If
  neither Docker nor a native PostgreSQL install is allowed, the SQLite fallback under
  "Reconsider when" applies.
- **Date:** 2026-10-21

## Context

We need documents, runs, extractions (JSON), append-only corrections, audit events and a job queue.
Two processes (API and worker) write concurrently. Migrations must be reliable.

## Alternatives

| Option | For | Against |
|---|---|---|
| **PostgreSQL 18** in Docker Compose (or installed natively) | JSONB; transactional DDL, so migrations are all-or-nothing; `SKIP LOCKED` makes it a job queue too [INF-9]; production-like | Needs Docker or a native install (assumption A-2 is unverified) |
| SQLite | No server; a file | Weaker concurrent writes from two processes; no `SKIP LOCKED`; a different SQL dialect from any later deployment |
| A document database | Flexible JSON | Weak relational integrity for runs, corrections and audit; one more technology |

## Decision

- PostgreSQL 18, the current major version, supported until 2030-11-14 [INF-5].
- SQLAlchemy 2.1 and Alembic 1.20 [INF-4], with psycopg 3 as the driver [INF-6].
- Phases 1.1–1.5 need no database: the CLI writes JSON files. The database arrives in Phase 1.6.

## Rationale

- One database serves both data and the job queue (ADR-0010). That removes the main reason people
  add Redis.
- Transactional migrations reduce the risk of a half-applied schema.

## Consequences

- Integration tests need a PostgreSQL instance (the Compose service). They are marked so the
  unit suite runs without it.
- psycopg 3 is LGPL-3.0-only [INF-6]. Using it unmodified, as a library, fits ADR-0019. It is
  noted for awareness.

## Verified facts relied on

INF-4, INF-5, INF-6, INF-9.

## Reconsider when

**Phase 0 shows that neither Docker nor a native PostgreSQL install is allowed on this laptop.**
Then use SQLite for local development with a database-agnostic repository layer, and a different
queue (Huey's SQLite backend [INF-11], or a polling table).

## Validating experiment

**E12**, the queue spike, also exercises migrations and concurrent writes from two processes.
