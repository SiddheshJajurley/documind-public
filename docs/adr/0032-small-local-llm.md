# ADR-0032: A small local LLM (Qwen3.5-2B) fills gaps the rules leave, never confirming itself

- **Status:** Accepted (your decision, 2026-10-26, after E06)
- **Date:** 2026-10-26

## Context

- The label rules are precise but need known wording: on an unseen layout they found 40 of 160
  fields (E06), with none wrong.
- You asked for a lightweight model you can run and improve, preferably from the Chinese open
  families. Research (docs/PHASE3_DESIGN.md) pointed to Qwen3.5-2B (Apache-2.0, 1.3 GB).

## Decision

- **Model:** Qwen3.5-2B, GGUF Q4_K_M (pinned commit, `scripts/fetch_models.py`), on llama.cpp's
  server in its own container (Compose profile `llm`, image digest pinned), CPU only, 8 threads.
- **Mode `fill`** (`ExtractionSettings.llm_mode`, `DOCUMIND_LLM_MODE`, CLI `--llm`): the LLM is
  asked only when a field is in conflict or a wanted field (required, supplier, subtotal, tax) is
  missing. **Off by default.**
- **Safety, by construction and by rule:**
  - its answer is constrained to a per-page JSON Schema: amounts, dates, numbers and currencies can
    only be values the page shows;
  - every value must then be **found on the page by the evidence linker** (E05: 0 of 1,340
    slightly-wrong values found), or it is discarded;
  - an LLM value is never trusted on its own: unless an arithmetic rule confirms it, the field goes
    to review (`llm_value_unconfirmed`);
  - it never overrides a value the rules found.
- `check` mode (disagreement as a review reason) exists but is not recommended (E06: 23 alarms, 0
  real catches).

## Consequences

- **E06:** unseen layout 40 → 160 of 160 fields, 0 wrong, 0 accepted with a wrong field; about 15 s
  per call, only on documents with gaps.
- On OCR'd documents its 2 fills were both wrong; both were sent to review. Reviewers should know.
- About 3 GB of RAM while the `llm` service runs; models stay under `var/models/` (not in git).
- Next (Phase 5): fine-tune it on the RTX 4060 (LoRA fits in ~5 GB) on our own corrected outputs.
