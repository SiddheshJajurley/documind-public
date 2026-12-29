# ADR-0012: FastAPI and Pydantic v2 for the HTTP API and all schemas

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

We need typed request and response models, JSON Schema for the extraction contract, multipart
uploads, and OpenAPI documentation. The same types should serve the API, the database JSON payloads
and the evaluation harness.

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **FastAPI 0.157.0 + Pydantic 2.14.1** | MIT / MIT [INF-1, INF-3] | Pydantic models generate JSON Schema (Draft 2020-12) and OpenAPI 3.1; discriminated unions; strict mode [INF-3]; `UploadFile` spools to disk [INF-1] | No default request-body size limit (Starlette) [INF-2]; we must enforce it |
| Django + DRF | Batteries included (admin, ORM, auth) | A second ORM and schema system alongside Pydantic; heavier |
| Litestar, Flask | Fine frameworks | Less alignment with Pydantic-first schemas (Flask), or less familiar (Litestar) |

## Decision

- FastAPI for HTTP. Pydantic v2 models are the single source of truth for the IR, the extraction
  schemas and the API payloads.
- Upload size is enforced by our own streaming check: read in chunks, abort with 413 once the
  limit is exceeded.
- Errors are RFC 9457 `problem+json`.

## Rationale

Pydantic already defines the contract (proposal E). FastAPI exposes those models without a
translation layer, and the JSON Schema snapshot tests (ADR-0013) come almost for free.

## Consequences

- Starlette added `max_body_size` and a `RequestBodyLimitMiddleware` in 1.6.0, but FastAPI does
  not expose them, and support is unverified [INF-2]. So the limit lives in our upload handler,
  and later also in a reverse proxy.
- Run the server with `python -m uvicorn …` (launchers are blocked on this laptop; ADR-0002).

## Verified facts relied on

INF-1, INF-2, INF-3.

## Reconsider when

We need features FastAPI lacks that a framework change would give cheaply. None are expected.

## Validating experiment

- Phase 1.6 tests: a 25 MiB + 1 byte upload returns 413 without the whole body being buffered in
  memory (watch RSS).
- The generated OpenAPI document matches its committed snapshot.
