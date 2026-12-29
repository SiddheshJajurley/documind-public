# ADR-0017: structlog JSON logs and Prometheus metrics now; OpenTelemetry later

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

We need to follow a document through the API, the queue and the worker; to measure stage latency
and failure rates; and to know which model versions produced each result. Logs must not leak
document content.

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **structlog JSON logs carrying `request_id`, `job_id`, `document_id`, `run_id` and `stage`; prometheus-client `/metrics`; component versions stored in `pipeline_runs`** | MIT or Apache-2.0 [INF-12]; Apache-2.0 [INF-14] | Simple; greppable; correlation by IDs across two processes | No distributed traces |
| OpenTelemetry traces, metrics and logs | Apache-2.0; traces and metrics stable, **logs still "Development"** [INF-13] | The standard for multi-service tracing | Collector setup; logs signal not stable; little gain with two processes |

## Decision

- structlog for JSON logs and prometheus-client for metrics.
- A redaction processor drops or masks field values, OCR text and filenames at INFO and above.
  A unit test proves it.
- Model and version tracking lives in the database (`pipeline_runs.components`), not in logs.

## Rationale

Two processes joined by IDs do not need distributed tracing. The redaction requirement is easier to
enforce in one logging pipeline we control.

## Consequences

- A metrics catalog: documents processed, stage durations (histograms), failures by error code,
  review rate, queue depth.
- Dashboards are optional and later.

## Verified facts relied on

INF-12, INF-13, INF-14.

## Reconsider when

A third process type or a second machine joins (Phase 6 GPU worker), *and* OpenTelemetry logs are
stable.

## Validating experiment

- **Redaction test:** process a fixture with a known IBAN and invoice number; assert neither
  appears in captured logs.
- **Correlation test:** one upload's `request_id` appears in both the API log and the worker's
  `job_id` log lines.
