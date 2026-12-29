# ADR-0020: LiLT, not LayoutLMv3, for the fine-tuning milestone

- **Status:** Accepted on 2026-10-21 (decision M-12 approved)
- **Date:** 2026-10-21

## Context

Phase 5 (optional) fine-tunes a pretrained model on a manageable dataset, on an RTX 4060 with
8 GiB. The model must be permissively licensed (ADR-0019), fit in memory, and produce
evidence-friendly output.

## Alternatives

| Model | Params [V] | Weights license [V] | Input | Fit on 8 GiB [E] | Evidence |
|---|---|---|---|---|---|
| **LiLT-RoBERTa-base** | 130,755,522 [MOD-4] | **MIT** [MOD-4] | OCR text + 2-D boxes | Full fine-tune ≈ 1.95 GiB of weight and optimizer state, plus ~1.3–2.6 GiB of activations at batch 4–8 and sequence 512 (proposal G.3). Plausible. | By construction: every labeled token has a box |
| LayoutLMv3-base | 125,327,490 [MOD-3] | **CC BY-NC-SA 4.0** [MOD-3] | Text, boxes and image patches | Similar | By construction |
| LayoutLM v1 base | 113M [MOD-1] | MIT [MOD-1] | Text + boxes | Smaller | By construction; older |
| Donut-base | ≈202M (estimated from file size) [MOD-6] | MIT [MOD-6] | Image only | Large input (2560×1920 default); must be measured | None: generative output must be grounded afterwards |
| UDOP-large | 741,653,504 [MOD-5] | MIT [MOD-5] | Image, text, boxes | Full fine-tune ≈ 11 GiB of state alone (741.65M × 16 B). **Does not fit** without LoRA. | — |
| 2–4B VLM with QLoRA | 2.1–4.7B [MOD-10, MOD-11, MOD-14] | Apache-2.0 | Image + text | Plausible but unproven (proposal G.3) | Must be grounded |

## Decision

- **LiLT** for experiment E08: token classification with BIO tags over our schema's header fields.
- **Donut** as the OCR-free comparison (E09), starting with the published CORD fine-tune as a
  zero-training reference.
- **VLM QLoRA** only if the zero-shot experiment (E10) shows promise.

## Rationale

- LiLT is permissive, small and text-plus-layout.
- Its language-independent layout stream means a later move to other languages changes only the
  text encoder.
- It produces grounded predictions by construction, which fits the evidence model.

## Consequences

- We need token-level BIO labels. They can be derived from our gold field boxes by labeling the OCR
  tokens whose centers fall inside each box. **This derivation is itself a source of label noise
  to measure.**
- Training data: CORD train (CC BY 4.0), FATURA templates not in test, and synthetic templates not
  in test (ADR-0021).

## Verified facts relied on

MOD-1, MOD-3, MOD-4, MOD-5, MOD-6, MOD-10, MOD-11, MOD-14.

## Reconsider when

- E08 shows the text-plus-layout signal is not enough (for example fields identified only by
  visual style). Then try a permissively licensed multimodal encoder or a VLM.
- Or a newer permissively licensed layout encoder appears.

## Validating experiment

**E08:**
- First measure peak VRAM at batch 2, 4 and 8 with `torch.cuda.max_memory_allocated()` and compare
  it with the G.3 estimate.
- Then fine-tune and compare per-field F1 with the rule baseline on the frozen test set, with
  confidence intervals.
