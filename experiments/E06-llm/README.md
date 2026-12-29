# E06: does a small local LLM help, and is it safe?

**Question.** Stage 3.4 adds a small LLM as an extra candidate generator
([docs/PHASE3_DESIGN.md](../../docs/PHASE3_DESIGN.md)). Does it raise recall on a layout the
rules have never seen, without ever getting a wrong value accepted? Which model, at what speed,
on this laptop's CPU (i5-1335U, no GPU)?

**Setup** (2026-10-26)
- **Models** (`scripts/fetch_models.py`, pinned commits, Apache-2.0): Qwen3.5-0.8B, Qwen3.5-2B,
  Qwen3-4B-Instruct-2507, all GGUF Q4_K_M, on llama.cpp build 11889 (`ghcr.io/ggml-org/llama.cpp:server`,
  digest pinned in compose.yaml), temperature 0, thinking off, answer constrained by a per-page
  JSON Schema (amounts, dates, numbers and currencies limited to what the page shows).
- **Documents:** 20 invoices in an **unseen layout** (`synth.invoice_unseen`: "Ref. no.",
  "Issued", "Settle before", "Net amount", "Amount due"), and the 40 OCR'd bench-v0 dev documents
  replayed from the default OCR setup's cached words (same input for every model and mode).
- **Modes:** `off` (rules alone), `fill` (ask the LLM when a wanted field is missing or in
  conflict; use only values found on the page), `check` (always ask; a disagreement is a review
  reason).
- **Reproduce:** `python experiments/E06-llm/run.py --model <name> --threads <n> --modes off,fill,check`.

## E06a: speed (llama-bench, 600 prompt tokens, 200 generated)

| Model | Size | Prompt (best) | Generation (best) |
|---|---|---|---|
| Qwen3.5-0.8B | 0.53 GB | 86 tok/s (10 threads) | 11.7 tok/s (4 threads) |
| Qwen3.5-2B | 1.28 GB | 86 tok/s (8 threads) | 8.2 tok/s (8 threads) |
| Qwen3-4B-Instruct-2507 | 2.50 GB | 32 tok/s (8 threads) | 6.8 tok/s (6 threads) |

More threads than 8 slows generation (the chip has 2 performance and 8 efficiency cores).

## E06b/c: accuracy

| | Rules alone | **Qwen3.5-2B, fill** | Qwen3.5-0.8B, fill | Qwen3-4B, fill |
|---|---|---|---|---|
| **Unseen layout: fields right / wrong / missed (160)** | 40 / 0 / 120 | **160 / 0 / 0** | 158 / 2 / 0 | 160 / 0 / 0 |
| OCR'd bench docs: right / wrong / missed (300) | 283 / 11 / 6 | 283 / 13 / 4 | 283 / 13 / 4 | 283 / 13 / 4 |
| **Accepted with a wrong field** | 0 | **0** | 0 | 0 |
| Seconds per LLM call (median) | | 14-18 | 6 | 21 |

- **Unseen layout:** the LLM found every field the rules missed (document number, both dates,
  supplier, subtotal, total). The amounts were then confirmed by the arithmetic rules; the number,
  dates and supplier, which no rule can confirm, go to review as `llm_value_unconfirmed`.
- **OCR'd documents:** the rules already had almost everything; the LLM was asked 3 times and
  filled 2 fields, **both wrong** (a subtotal on a very noisy scan; an item code "TN-2420" as the
  document number on a blurred scan). Neither could be accepted: both were flagged
  `llm_value_unconfirmed` and the documents were in review anyway.
- **`check` mode:** 23 disagreements on the OCR'd documents, none of them correcting a rule
  error. Rejected: it would only add reviews.

## Three bugs found on the way (all in our code, all fixed)

1. **Every model answered `null` for every amount** while getting numbers and dates right. The
   schema offered amounts as strings (`"4,933.18"`); a model writes an amount as a bare number, the
   grammar allowed only a quote or `null`, and `null` won. Offered as JSON numbers, the 2B model got
   all of them right. (`llm/propose.py`; the client reads numbers as exact `Decimal`.)
2. **"20%" offered as a document number** (and chosen once): percentages and times are no longer
   offered.
3. **The fill trigger fired on every invoice,** because invoices never print "amount paid". It now
   fires only for a conflict, or a missing required field, supplier, subtotal or tax.

## Decision (ADR-0032)

**Adopt Qwen3.5-2B in `fill` mode, as an optional component, off by default.** It meets the
adoption rule: recall on the unseen layout 25% → 100%, accepted-with-a-wrong-field 0. The 4B model
is no better here and ~40% slower; the 0.8B is 3x faster but made 2 wrong choices.

## Limits

- **One unseen layout, synthetic.** Real documents will be messier; the 100% will not hold.
- **On OCR'd text the LLM's fills were wrong 2 of 2 times.** Safe (never accepted), but a reviewer
  should treat `llm_value_unconfirmed` on OCR'd documents with suspicion.
- ~15 s per call on this CPU; it only runs when the rules leave a gap.
- No fine-tuning yet (Phase 5, on the RTX 4060).
