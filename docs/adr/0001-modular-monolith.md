# ADR-0001: A modular monolith with API and worker processes

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

DocuMind has 15 logical modules (ingestion through evaluation). One person builds and runs it on a
laptop. Processing a document takes seconds to minutes and must not block HTTP requests. Nothing
in the requirements calls for independent scaling or independent deployment of modules.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Modular monolith**: one package; two processes (API and worker) from one image | One codebase, one lockfile, one test run. Module boundaries enforced by interfaces and import rules. Easy to debug. | Discipline is needed to keep modules from reaching into each other |
| Microservices (OCR service, extraction service, …) | Independent scaling and deployment; language freedom | Network calls, serialization, service discovery, distributed tracing, versioned internal APIs: all cost and no benefit at one user and one machine |
| A single process (API does the work inline, or `BackgroundTasks`) | Simplest | Jobs are lost on restart; no retries; long requests; one hostile PDF can stall the API |

## Decision

A modular monolith. The API and worker processes run from the same package and image and
communicate only through PostgreSQL (the job queue) and the blob store.

## Rationale

- The process split is the one separation that buys something real: a slow or crashing pipeline
  cannot take the API down.
- Everything else, splitting into services, would add operational cost with no requirement
  behind it.
- Module boundaries are kept honest by interfaces (`OcrEngine`, `FieldExtractor`, …), not by
  network hops. An import-linting rule (for example, "`domain` imports nothing from DocuMind")
  checks them in CI.

## Consequences

- Scaling means more worker processes on the same machine, which is enough for this scope.
- A GPU model lives in exactly one worker process, so VRAM is not shared by accident.

## Verified facts relied on

None. This is a design judgment.

## Reconsider when

- A component needs hardware the others do not have, *and* it must be shared by several workers.
  The likely case is a GPU inference worker on the training laptop serving a CPU deployment.
  Even then the first step is a second worker type pulling from the same queue, not a service with
  its own API.
- Or a module must be released on a separate schedule.

## Validating experiment

None needed. The risk is low, and the decision is cheap to revisit because the interfaces already
exist.
