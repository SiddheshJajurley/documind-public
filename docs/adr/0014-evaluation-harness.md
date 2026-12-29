# ADR-0014: The evaluation harness lives in the package; benchmarks are manifests; the test set is frozen

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

The spec requires a reproducible evaluation harness *before* advanced model work, a fixed held-out
test set, and comparison of versions against it.

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **Our own harness (`documind.evaluation`) + JSONL manifests with sha256 per document + data fetched by scripts into `var/`** | Ours | Metrics defined exactly as in proposal I.2; runs in CI; no extra service | We write the metric code (also the learning goal) |
| DVC for data versioning | Apache-2.0 [INF-22] | Tracks large data with Git-like commands | Another tool; manifests with hashes are enough at ~150 documents |
| MLflow for experiment tracking | Apache-2.0 [INF-22] | UI, run comparison | A server and database for what a JSON report per run covers today |

## Decision

- **Harness and reports.** `documind eval run --suite … --split dev|test` writes a JSON report and
  a Markdown summary. The report includes: suite, manifest hash, pipeline config hash, component
  versions, hardware, metrics with bootstrap intervals, and per-document error tables.
- **Comparisons.** `documind eval compare A B` runs a paired bootstrap.
- **Frozen test split.** The test manifest's hash is committed. The test split runs only with
  `--final`, and every such run is logged.
- **CER and WER** use `jiwer` (Apache-2.0) [DS-19], with our own documented normalization.

## Rationale

The metric definitions are part of the design, so implementing them is part of the work. Tracking
infrastructure can come later; the triggers are below.

## Consequences

- Per-document error tables for private data are written under `var/`, never committed.
- Baseline snapshots in `eval/baselines/` are committed for public and synthetic suites only.

## Verified facts relied on

INF-22, DS-19, DS-20.

## Reconsider when

- Datasets exceed what scripts plus hashes manage comfortably (several GB, many versions): adopt
  DVC.
- More than about 20 experiment runs need side-by-side browsing: adopt MLflow or similar.

## Validating experiment

- Metric unit tests against hand-computed examples, including a wrong value counting as both FP
  and FN.
- A deliberately planted template leak must be caught by the split-integrity test.
