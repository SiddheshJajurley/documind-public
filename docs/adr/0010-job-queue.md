# ADR-0010: A PostgreSQL-backed job queue (Procrastinate); no Redis

- **Status:** Accepted on 2026-10-21 (decision M-6 approved). **Validated by E12 on 2026-10-22**
  ([experiments/E12-queue-spike](../../experiments/E12-queue-spike/README.md)): with a worker
  killed mid-job, 50/50 jobs finished, none lost or duplicated, the killed job re-run within
  34 s. One addition was required: Procrastinate does not re-queue a dead worker's job itself,
  so a high-priority periodic task does (`documind.jobs.tasks.retry_stalled_jobs`). The
  `SKIP LOCKED` fallback is not needed.
- **Date:** 2026-10-21

## Context

Documents are processed in the background with retries, timeouts, no duplicate concurrent
processing of the same document, periodic maintenance (retention, orphan clean-up), and safe
recovery when a worker crashes.

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **Procrastinate 3.10.0** | MIT [INF-7] | Uses the PostgreSQL we already have; retries, task locks, **queueing locks** (one job in `todo` per key), periodic tasks [INF-7] | Async-first API. How a sync, CPU-bound task behaves in its worker must be checked (E12). |
| PgQueuer 1.6.0 | MIT [INF-8] | `SKIP LOCKED` plus LISTEN/NOTIFY; cron | Younger; async-first |
| Our own `jobs` table with `SELECT … FOR UPDATE SKIP LOCKED` [INF-9] | — | ~200 lines; you learn exactly how a queue works | We would own visibility timeouts, heartbeats and retry logic, which have subtle bugs |
| Celery, Dramatiq, RQ, arq | Various [INF-10] | Mature, widely known | Need Redis or RabbitMQ: a second piece of infrastructure with no requirement behind it |
| FastAPI `BackgroundTasks` | — | Zero setup | Lost on restart; no retries; runs inside the API process |

## Decision

- Procrastinate, validated by **E12** before Phase 1.6 closes.
- If E12 shows friction with sync, CPU-bound tasks, fall back to our own `SKIP LOCKED` table,
  which is also a good learning exercise.

## Rationale

The PostgreSQL we already run can be the queue, with transactional enqueueing: the document row
and its job are committed together. Redis would add an operational component to solve a
throughput problem we do not have.

## Consequences

- Job state lives in PostgreSQL, so backups include it.
- Throughput is bounded by worker processes, not by the queue, at our scale.

## Verified facts relied on

INF-7, INF-8, INF-9, INF-10.

## Reconsider when

The queue itself (not the workers) is measured as the bottleneck, or we need fan-out or streaming
that PostgreSQL handles poorly. Neither is expected before Phase 6.

## Validating experiment

**E12:**
- Enqueue 50 jobs and run 2 workers.
- Kill one worker mid-job and confirm the job is retried and completed exactly once.
- Confirm a duplicate enqueue for the same document is refused by the queueing lock.
- Confirm a CPU-bound sync task does not stall the worker's heartbeat.
