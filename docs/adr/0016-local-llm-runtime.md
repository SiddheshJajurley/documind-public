# ADR-0016: Ollama as the optional local LLM runtime, behind a `FieldExtractor` adapter

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

Phase 3 may add an LLM candidate generator (proposal G3). It must:
- run locally, on CPU (development laptop) and on GPU (training laptop);
- constrain its output to our JSON Schema;
- be optional, so the basic pipeline never needs it.

## Alternatives

| Runtime | License [V] | Schema-constrained output | Windows / WSL2 | Notes |
|---|---|---|---|---|
| **Ollama v0.40.7** | MIT [RUN-1] | Yes: `format` accepts a JSON Schema (plain `"json"` does not enforce one) [RUN-1] | Native Windows app (driver 551.61+); on WSL2 the docs cover Docker with the container toolkit [RUN-1] | Simple model management; HTTP API |
| llama.cpp server | MIT [RUN-2] | GBNF grammars; JSON Schema with documented gaps (nested `$ref`, `prefixItems`) [RUN-2] | Builds on both | Most control; more setup |
| vLLM v0.32.0 | Apache-2.0 [RUN-5] | Yes (xgrammar) [RUN-4, RUN-5] | **No native Windows**; WSL only [RUN-5] | Built for throughput serving; heavy for one user |
| transformers + Outlines | Apache-2.0 [RUN-3] | Yes [RUN-3] | Both | In-process, so VRAM is shared with other models in the worker |

## Decision

- Ollama, behind an `LlmFieldExtractor` adapter that sends the schema in `format` and returns
  `Candidate`s.
- Model candidates: **Qwen3-4B-Instruct-2507** (Apache-2.0, 4.02B parameters) on the GPU laptop and
  **Qwen3-1.7B** (Apache-2.0) for CPU [MOD-12]. **Phi-4-mini-instruct** (MIT) is the comparison
  [MOD-15].
- Every call records: model name and digest, quantization, prompt template hash, schema hash and
  options. These go into the run's `components`.

## Rationale

The simplest way to get schema-constrained output on both machines. Its HTTP API also isolates
model memory from the worker process.

## Consequences

- Our schema must avoid JSON Schema features that runtimes skip silently. Keep the LLM-facing
  schema flat, with no `$ref` [RUN-2].
- **Schema-valid does not mean correct**: grounding and validation still apply (ADR-0007).

## Verified facts relied on

RUN-1, RUN-2, RUN-3, RUN-4, RUN-5, MOD-12, MOD-15.

## Reconsider when

- E06 shows the LLM adds no recall on unseen templates: drop the adapter.
- Or we need batch throughput (many documents per minute): consider vLLM on Linux.
- Or Ollama drops schema-constrained output.

## Validating experiment

**E06:** rules vs rules + LLM candidates on bench-v0 dev. Measure recall on unseen templates, the
silent-error rate, the grounding rate of LLM values, latency, and peak VRAM and RAM.
