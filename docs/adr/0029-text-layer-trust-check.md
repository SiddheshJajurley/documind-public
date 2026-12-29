# ADR-0029: A PDF's text layer is checked against the rendered page before it is trusted

- **Status:** Accepted (2026-10-22; built as Stage 2.3 on your "move to the next phases")
- **Date:** 2026-10-22

## Context

- Text-layer PDFs are the only documents DocuMind accepts without a human, and their text layer
  was trusted as is.
- **E26** built 80 hostile PDFs where the text layer differs from the page (hidden OCR layers
  with other values, white text, an image over a value, broken character maps, garbage
  layers). **40 of 80 were accepted with a wrong field**, including amounts changed so that the
  arithmetic still added up (risk R07). No validation rule can catch these.

## Decision

Before a text layer is used (`pdf/trust.py`, `pipeline/process.py`):
1. **Garbage** (> 20% of words unusable characters): the layer is ignored; the page is OCR'd.
2. **Hidden words** (no ink under the box): dropped before extraction.
3. **Cross-check:** every value word of 8 header fields is cropped from the rendered page and
   read by OCR (Tesseract, then RapidOCR for words Tesseract did not confirm). A field whose
   words no engine confirms goes to review: `text_layer_mismatch`.
4. **No OCR available:** review, `text_layer_unverified`. A text layer is never accepted
   unchecked.

The check is versioned in the settings hash; `process_bytes(verify_text_layer=False)` exists
only to measure the system without it.

## Consequences

- **E26:** accepted with a wrong field 40 → 0 of 80 hostile PDFs; 0 false alarms in 718 words
  checked on 80 clean and benign PDFs; all 60 clean PDFs still accepted.
- Hidden white text no longer causes a conflict (10 invoices now accepted correctly), and
  garbage layers are read by OCR (79 of 80 fields right instead of none).
- **Cost:** text-layer PDFs take about 1.7 s instead of 0.35 s, and they now need the OCR
  engine (the worker always has it).
- Line items and currency are not cross-checked yet (see the design doc's limits).
