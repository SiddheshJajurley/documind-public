# ADR-0047: The Phase 5 kit: a LiLT word tagger that proposes, rules that decide

- **Status:** Accepted (your decisions, 2026-10-30/31: "Full Phase 5 kit", the downloads for a CPU
  smoke test, fine-tuning on the RTX 4060 as the last step)
- **Date:** 2026-11-02

## Context

The CPU rules read unfamiliar layouts poorly: F1 0.70 on bench-v1's held-out layouts and 0.71 on
bench-real dev. They fail safely, by sending documents to review, but they fail. Phase 5 (stage
5.2, E08) trains LiLT, a layout-aware model, on CORD and FATURA. The kit must be ready so the
RTX 4060 laptop only runs commands (docs/PHASE5_KIT.md).

## Decision

1. **The model proposes, the rules decide.** `documind/models/tagger.py` tags each OCR word, and
   the tagged words become field values, parsed by the same normalizers as the rules.
   - It is used like the LLM (ADR-0032): in "fill" mode it fills only fields the rules left
     missing or in conflict;
   - its values are words on the page, noted `proposed_by_model`, and they are a review reason
     (`model_value_unconfirmed`) unless a rule (the arithmetic) confirms them;
   - in "check" mode a disagreement with the rules is a review reason.
   **No acceptance path changes:** a model can raise recall, never accept what nothing checks.
2. **The training data never touches what is measured.**
   - CORD's train split, and FATURA's 30 training templates;
   - FATURA words come from DocuMind's own OCR (the same reader the tagger sees), tagged from the
     labelled regions;
   - validation: 10% of CORD and 3 FATURA templates.
   bench-real dev and test are never trained on.
3. **Training** (`scripts/train_lilt.py`):
   - LiLT-roberta-en-base (MIT, pinned revision), word windows of 160;
   - AdamW with warm-up and linear decay, bf16 or fp16 on CUDA;
   - the best epoch by validation macro F1 is kept;
   - peak GPU memory and the data's sha256 are recorded with the model.
4. **Packaging:**
   - PyTorch and transformers are optional extras (`train` plus `cu128` or `cpu`, conflicting by
     design), never in the default install or the production image;
   - `scripts/fetch_datasets.py` and `scripts/make_bench_real.py` recreate the frozen benchmark on
     any machine;
   - `scripts/gpu_check.py` is stage 5.1;
   - output schemas 1.2.0 (credit and delivery notes 1.1.0) add an optional `tagger` block;
   - `--tagger` / `--tagger-mode` on the CLI, `DOCUMIND_TAGGER(_MODE)` for the API and worker.

## Consequences

- **Smoke-tested on CPU** (`tests/unit/test_phase5_kit.py`):
  - the export (CORD, and FATURA via OCR on one image);
  - 2 training steps of a tiny untrained model, saved and loaded;
  - extraction with the tagger in fill and check modes, the output valid against the 1.2.0 schema;
  - the aggregation rules (most probable parseable word; date runs; probability floor 0.5).
- **Found on the way:**
  - a crash for scanned images in the photo pipeline: a scan skipped the outline, then the code
    asked the missing outline about competing regions. Fixed, with a test;
  - FATURA's label words ("TAX:VAT") were tagged as values. Now only words with digits can be
    numbers, dates or amounts.
- **Not verified here:** the learning itself, GPU memory and speed. That is tonight's run on the
  4060.
- **The decision to adopt the model** (as a fill or check step in production, which needs PyTorch
  in the image) waits for the bench-real comparison: rules alone against rules + LiLT, the test
  split run once per system (ADR-0045). It goes in ADR-0048.
