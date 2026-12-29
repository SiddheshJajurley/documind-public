# ADR-0028: Tesseract + RapidOCR is the default OCR setup

- **Status:** Accepted (your decision, 2026-10-22)
- **Date:** 2026-10-22

## Context

- **Before:** Tesseract 5.5 read every page in up to six views, and the views voted. When every
  view made the same mistake ("7.13" read as "Hels"), the vote could not fix it.
- **E25** (`experiments/E25-ocr-bakeoff/`) compared three setups on 104 documents:
  Tesseract alone, RapidOCR alone, and Tesseract with RapidOCR as one more voter. The combination
  was the best (field F1 0.961 → 0.979, item rows 92.5% → 96.5%), and neither safety number
  moved from 0.
- **Open question from E25:** RapidOCR's one vote could be outvoted by six Tesseract views. A
  vote weight of 2 and 3 was tested too.

## Decision

- **Default setup:** `DOCUMIND_OCR=tesseract+rapid`. Tesseract keeps its views, unread-ink
  recovery and the amount re-read; RapidOCR reads each page once and votes.
- **Vote weight 2** (`DOCUMIND_OCR_VOTER_WEIGHT`, default 2): RapidOCR's vote counts as two
  Tesseract views. Weights 2 and 3 gave the same fields (F1 0.980, 10 wrong); 2 is the smaller
  change from the tested weight 1.
- **RapidOCR is a main dependency** (it was an optional extra). Its models ship inside the wheel,
  so nothing is downloaded at run time; the Docker image includes it.
- **Fallback:** if RapidOCR cannot load, the default reads with Tesseract alone and logs a
  warning. `DOCUMIND_OCR=rapid` fails instead, since it was asked for explicitly.
- **Traceability:** each output names the setup (`source.ocr`, e.g. "tesseract+rapidocr (voter
  weight 2)"), and the setup is part of the settings hash, so a stored file is read again after
  a change of setup instead of returning the old result.
- **The calibrator was rebuilt** on outputs of this setup only (version
  `field-confidence-20261022-tesseract+rapid-w2`).

## Consequences

- **Slower:** about 14 s instead of 7 s per OCR'd document on this laptop (bench-v0 dev
  medians), still CPU only (ADR-0022).
- **Bench-v0 dev:** micro F1 0.957 → 0.978; wrong-value rate 0.029 → 0.015; errors 26 → 13;
  still 0 accepted with a wrong field and 0 item lists verified but wrong.
- **Scans gain the least** (F1 0.880 → 0.936). RapidOCR alone reads them at 0.987, but even at
  weight 3 the Tesseract views win where they agree on a wrong reading ("Fabrikam Furniture
  Lid"). Fixing that needs a different combination rule, not a bigger weight.
- Changing the setup (or the weight) means rebuilding the calibrator:
  `python scripts/build_calibration.py`.
