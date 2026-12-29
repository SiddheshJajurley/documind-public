# ADR-0061: The tagger runs on ONNX Runtime; no PyTorch in production

- **Status:** Accepted (your decision, 2026-11-06: "Yes: build Part B as designed, and also export
  the base LiLT to measure real-size speed, fp32 against int8. Log everything.")
- **Date:** 2026-11-06

## Context

The trained word tagger (LiLT, ADR-0047) ran only through PyTorch and transformers. Those come
with the `train` extra and are never in the production image, so a trained tagger could not run
in production. Production already ships ONNX Runtime, for RapidOCR. Design:
[ONNX_DESIGN.md](../ONNX_DESIGN.md), Part B of
[ACCURATE_LIGHT_DESIGN.md](../ACCURATE_LIGHT_DESIGN.md).

## Decision

- **`scripts/export_onnx.py DIR [--int8]`**, on a machine with the `train` extra:
  - **What it writes:** `model.onnx` (opset 17). LiLT's forward takes
    `(input_ids, bbox, attention_mask)`, so the export goes through a wrapper with named inputs;
    by position, the exporter would swap two of them.
  - **The self-check:** the tagger's own windows over 20 synthetic invoice pages go through
    PyTorch and ONNX Runtime. Logits must agree within 1e-3 and every word's tag must be the
    same; otherwise `model.onnx` is removed and the script fails.
  - **The check record** goes to `model.onnx.json`, with the sha256 of the weights it came from.
  - **`--int8`** adds `model.int8.onnx` (`quantize_dynamic`). It is measured, never loaded by
    production.
- **`models/tagger.py`:**
  - `load` picks `OnnxTagger` whenever `model.onnx` is there, else the PyTorch `Tagger`, so
    training and an unexported model still work. The proposer adapter (ADR-0052) is unchanged.
  - `OnnxTagger` uses ONNX Runtime and the `tokenizers` library only. It tokenizes as
    transformers' LayoutLMv3 tokenizer does: words pre-split, a word's box on each of its
    sub-words, [0, 0, 0, 0] on the special tokens, truncation at 512. The windows and aggregation
    are shared with `Tagger`.
  - **Stale exports are refused:**
    - `load` raises `StaleExport` when `model.safetensors` is present and differs from the
      weights recorded at export;
    - `scripts/train_lilt.py` deletes the exports whenever it saves new weights.
- **Dependencies:**
  - `tokenizers>=0.22` (Apache-2.0, about 3 MB) joins the production dependencies;
  - `onnx>=1.20` (Apache-2.0) joins the `train` extra, which `torch.onnx.export` needs.

## Consequences

**Measured, smoke model** (1 layer, 10 MB):
- fp32: largest logit difference 1.5e-7; 0 of 1,245 words tagged differently;
- int8: 2.6 MB, 14 words differ.

**Measured, real size: untrained base LiLT** (`lilt-roberta-en-base` at the revision
`train_lilt.py` pins, random tagging head; 20 pages, 1,245 words, this laptop's CPU, logged in
`var/logs/2026-11-06_onnx-base-speed.log`):

| Runtime | File | Median per page (one 160-word window) |
|---|---|---|
| PyTorch | 521 MB | 449 ms |
| **ONNX fp32** | 520 MB | **278 ms** |
| ONNX int8 | 131 MB | 156 ms |

- **ONNX fp32 vs PyTorch:** largest logit difference 2.6e-6, 0 tags differ. It is 1.6 times
  faster, without PyTorch.
- **int8:** 4 times smaller and 1.8 times faster than fp32, but **12.3% of words get a different
  tag** (largest logit difference 0.24). The tagging head is random, so its classes sit close
  together and flip easily; this overstates the loss. It still shows int8 must be measured on a
  trained tagger before it is trusted. Production loads fp32 only.
- **Tests** (`tests/unit/test_onnx_tagger.py`, a tiny random LiLT built per run):
  - logits and tags match;
  - the same tags and probabilities on a synthetic invoice;
  - a stale export is refused;
  - in a fresh process with only `model.onnx`, `tokenizer.json` and the meta, the tagger runs
    and neither `torch` nor `transformers` is imported.
- **The production image** (built under a test tag, 2026-11-06):
  - 497 MB against 476 MB, so `tokenizers` adds about 21 MB;
  - `torch` and `transformers` are absent;
  - the smoke tagger's `model.onnx` loads as `OnnxTagger` and tags, without importing `torch`
    (`var/logs/2026-11-06_image-check.log`).
- **Benchmarks** are unchanged: the tagger is off in every benchmark configuration.
- **A limit of the export:** it traces LiLT's attention mask with no padding. DocuMind never pads
  (one window per call), so this holds. Batching windows with padding would need a new export.

## Reconsider when

- A trained tagger exists:
  - export it;
  - measure int8's tag agreement on bench-real dev;
  - switch production to int8 only if it agrees closely enough.
- Windows should be batched: export with padding and a batch axis.
