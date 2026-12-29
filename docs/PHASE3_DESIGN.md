# Phase 3 design: structured extraction, evidence, and a small local LLM

**Status:** Phase 3 complete (2026-10-26). Results: E28 (routing, 292/292), schemas 1.0 with
contract tests, E05 (linker: 100% / 97.8% recall, 0 of 1,340 wrong values located), E06 (LLM:
unseen layout 40 → 160 of 160 fields, 0 accepted wrong), E14 (error injection: silent errors 381 →
262 of 1,920, the rest unfixable from one page). Decisions: ADR-0031, ADR-0032, ADR-0033.

Phase 3's goal: the output becomes a **complete, versioned, checkable document**, not just
"9 fields that are usually right". It has five stages. This document explains each in plain
words, then goes deep on the one you asked about: **a small LLM that runs on this laptop**.

## Where we start (what exists today)

| Thing | Today | Gap |
|---|---|---|
| Output format | One JSON shape, labelled `receipt/0.3.0` for **every** document, invoices included | No document type; no JSON Schema file a consumer can validate against |
| Rules | 11: arithmetic (R-ARITH-001..003), tax (R-TAX-001/002), payment (R-PAY-001), dates (R-DATE-001..003), required fields (R-REQ-001) | No measurement of *how often each rule catches a real error* |
| Evidence | Every field and item row has its word boxes | Built inside each extractor; nothing can ground an arbitrary value (which an LLM needs) |
| Extractors | Label rules ("Total:" → the number to its right), tuned on our 2 synthetic layouts | Unknown how they do on a layout they have never seen |

## The five stages, and the order I recommend

| Order | Stage | What it does, simply | Exit measurement |
|---|---|---|---|
| 1 | **3.5 Document-type routing** | Decide "invoice", "receipt" or "unknown" from the words (an "INVOICE" title, a due date, "Paid by card"...). Unknown → review. Done first because the schema depends on the type. | Confusion matrix on dev |
| 2 | **3.1 Schemas 1.0** | `invoice/1.0.0` and `receipt/1.0.0` as JSON Schema files (`schemas/`), each with its own required fields; every output validated against its schema in tests. | Contract tests: every bench output validates |
| 3 | **3.3 Evidence linker + E05** | One function: "given a value, find the words on the page that show it" (handles `1,234.56` vs `1234.56`, dates in any format, values split over two words). Today's extractors already ground their values; the LLM will need this. | E05: give it the *gold* values; grounding precision and recall |
| 4 | **3.4 Small LLM + E06** | An extra **candidate generator** next to the label rules (details below). | Adopted only if recall on unseen layouts rises **and** accepted-wrong stays 0 |
| 5 | **3.2 Error injection (E14)** | Take correct extractions, inject realistic errors (a swapped digit, a shifted decimal point, subtotal and total swapped, a date off by a month), and count which rule catches each. Shows the real safety net, rule by rule. | Detection and false-alarm rate per rule |

Purchase orders (`purchase_order/1.0.0` in the roadmap) wait until we have a generator for them.

## Stage 3.4 in depth: a small local LLM

### What an LLM would do here (and what it would not)

The pipeline today: **OCR → words with boxes → label rules → candidates → resolver → validation**.
The label rules are precise but brittle: they need a known label ("Total", "Invoice No") near the
value. On a layout we have never seen ("Amount to settle", a total in a box with no label), they
find nothing, and the document goes to review.

An LLM reads the OCR text the way a person skims a document and **proposes** values: "the total
is probably 298.87". In DocuMind it is **only another candidate generator**:

```
OCR words ──► label rules ─────► candidates ─┐
          └─► small LLM ──► proposed values ─┤─► ground each value in the OCR words (3.3)
                                             │      not found on the page? → discarded
                                             ▼
                              resolver + arithmetic + date rules ──► accept / review
```

It never gets the final word:
- **It cannot invent a value.** Every proposed value must be found back in the OCR words. We go
  further: the model's output is *constrained* so that, for amounts and dates, it can only choose
  among numbers and dates that actually appear on the page (see "grammar" below). It can choose
  wrongly, but not make one up.
- **The same rules judge it.** An LLM total that breaks subtotal + tax = total is rejected like
  any other candidate.
- **Disagreement is review.** If the rules say 298.87 and the LLM says 289.87, a person decides.

### Which model (research summary, sources in the research notes)

What matters for us, in order: a **permissive licence**; **small enough for this laptop's CPU**
(i5-1335U, 10 cores, 16 GB RAM, no GPU); **reliable JSON**; **fine-tunable on the RTX 4060
(8 GB)** later (Phase 5).

| Model | Size on disk (4-bit) | Licence | Why / why not |
|---|---|---|---|
| **Qwen3.5-2B** (Alibaba, March 2026) | 1.3 GB | Apache-2.0 | **Recommended.** Non-thinking by default (no wasted "reasoning" text); also reads images (one model for text and, later, vision); LoRA fine-tuning fits the 4060 (about 5 GB). Weakness: instruction following is modest without a grammar (IFEval 61) |
| Qwen3.5-0.8B | ~0.6 GB | Apache-2.0 | Fast baseline (~6-10 s/doc estimated); reported unreliable on receipts (missed tax and dates) |
| Qwen3-4B-Instruct-2507 | 2.5 GB | Apache-2.0 | Stronger (IFEval 83), non-thinking; ~2x slower; the 4B model that can be LoRA-tuned on 8 GB |
| Qwen3.5-4B | 2.7 GB | Apache-2.0 | Strongest small Qwen (IFEval 90) but thinks by default and does not fit bf16 LoRA on 8 GB |
| MiniCPM5-1B (OpenBMB) | ~0.6 GB | Apache-2.0 (secondary sources) | New (May 2026), little evidence yet |
| Hunyuan 0.5-4B (Tencent) | | **Licence excludes EU, UK, South Korea** | Avoid |
| Granite-4.0-micro (IBM), Gemma 4 E2B (Google) | 2-3 GB | Apache-2.0 | Non-Chinese controls for the comparison |

Your instinct holds on the evidence: at this size the Qwen family has the best mix of licence,
document skills (OCRBench 85 for Qwen3.5-2B) and tooling. **No model card reports a JSON
extraction score**, and published receipt studies show rankings change between clean text and
OCR text, so we must measure on our own documents.

### How it runs: the pieces, explained

- **Quantization (4-bit, "Q4_K_M").** A model's weights are numbers; storing each in 4 bits
  instead of 16 makes the 2B model 1.3 GB instead of 4 GB, and about 3x faster on a CPU, at a
  small accuracy cost.
- **GGUF + llama.cpp.** GGUF is the file format; llama.cpp (MIT licence) is the C++ program that
  runs it fast on CPUs. We run its `llama-server` in a Docker container, exactly like Tesseract
  today, and call it over HTTP: no new Python dependency in the pipeline.
- **Grammar-constrained decoding.** At each step the model picks the next token; llama.cpp can
  forbid every token that would break a given JSON Schema. So the output is *always* valid JSON
  with our fields. We build the schema **per document**: `total` must be one of the amounts
  actually read on this page, `date` one of the dates read. That is grounding by construction.
- **Thinking mode off.** Some models write a long "let me think" passage first; for a short JSON
  answer that only costs time. Qwen3.5-2B has it off by default.
- **Speed (estimated, to be measured first):** about 600 tokens of OCR text in and 200 out:
  ~13-20 s per document for Qwen3.5-2B on this CPU, ~6-10 s for 0.8B, ~30-45 s for 4B. For
  comparison, OCR of a photo takes ~15-20 s today. It would run only where it can help (see
  policy below), not on every document.
- **Improving it later (Phase 5, the 4060):** LoRA fine-tuning trains a small add-on (a few MB)
  on our own labelled outputs, then the merged model is exported back to GGUF for the CPU.

### When the LLM runs (policy, to be tuned by E06)

1. Not on text-layer PDFs whose fields all verified (nothing to gain).
2. On documents where the rules left a required field **missing** or in **conflict**, or the
   arithmetic failed.
3. In E06, on every document, to measure.

### Experiment E06 (the adoption test)

- **E06a, speed first:** `llama-bench` on this laptop for 0.8B, 2B, 4B (thread counts swept:
  the i5-1335U has 2 fast and 8 efficient cores). If 2B is over ~25 s per document, step down.
- **E06b, accuracy:** a **third, unseen layout** (new labels, different positions) generated
  for the test, plus bench-v0 dev. Compare: rules alone vs rules + LLM, per field.
  Adopt only if field recall on the unseen layout rises **and** accepted-with-a-wrong-field stays
  0 **and** items-verified-but-wrong stays 0.
- **E06c, the alternatives:** Qwen3.5-0.8B and Qwen3-4B-2507 on the same set; Granite-4.0-micro
  as the non-Chinese control.
- Optional, later: the same Qwen3.5-2B reading the **image** (vision) for documents OCR cannot
  read; tens of seconds per image on this CPU; its boxes are only hints and must be re-grounded.

### What it needs from you

- **Downloads:** the Qwen3.5-2B GGUF (~1.3 GB) and, for E06c, 0.8B (~0.6 GB) and a 4B
  (~2.5 GB) from Hugging Face; the official llama.cpp server Docker image (~100 MB). About 5 GB
  in total, kept under `var/models/` (not in git).
- Nothing else: CPU only, no API keys, no cloud.

## Risks

- **Speed on this CPU is an estimate**; E06a measures it before anything else is built.
- **llama.cpp support for Qwen3.5's new layer type (Gated DeltaNet)** is recent (early 2026);
  if it is slow or buggy on CPU, Qwen3-4B-Instruct-2507 (classic architecture) is the fallback.
- **The LLM may not help on our synthetic layouts at all,** because the rules were tuned on them.
  That is why E06b needs an unseen layout; a "no gain, not adopted" result is a valid outcome.
