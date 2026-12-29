# E25: OCR bake-off (Tesseract vs RapidOCR vs both)

**Question.** Does a second OCR engine fix the losses Tesseract cannot outvote ("7.13" read as
"Hels" in every view)? Design: [docs/SECOND_OCR_ENGINE_DESIGN.md](../../docs/SECOND_OCR_ENGINE_DESIGN.md).

**Setup** (2026-10-22)
- **Documents:** 104, through the full pipeline (flatten, OCR, extraction, decimal restoring,
  amount re-read):
  - the 40 OCR'd bench-v0 dev documents (20 invoice scans, 20 receipt photos);
  - 64 receipt photos, half in each receipt layout.
- **Engine:** RapidOCR 3.10.0 (PP-OCRv6 small, ONNX Runtime, CPU), as an optional extra.
- **Reproduce:** `python experiments/E25-ocr-bakeoff/run.py [setup ...]`.
- **How the three setups were run:** in separate runs on the same documents.
  - The Tesseract run is in `output/tesseract_summary.txt`.
  - The two RapidOCR setups are in their own reports. The RapidOCR-only setup was re-run after
    the bug below was fixed.

## Results

| 104 documents | Tesseract | RapidOCR alone | **Tesseract + RapidOCR voter** |
|---|---|---|---|
| **Field micro F1** | 0.961 | 0.935 | **0.979** |
| Fields right / wrong / missed | 652 / 21 / 11 | 613 / 15 / 56 | **666 / 11 / 7** |
| Scans: field F1 | 0.888 | **0.987** | 0.936 |
| Photos (bench): field F1 | 0.993 | 0.880 | **1.000** |
| Item rows right | 1558 / 1685 | 1445 / 1685 | **1626 / 1685** |
| Quantities right | 528 / 658 | 552 / 658 | **601 / 658** |
| Item lists verified | 75 | **90** | 84 |
| **Accepted with a wrong field / items verified but wrong** | 0 / 0 | 0 / 0 | **0 / 0** |
| Retake requests | 19 | 102 (see below) | 19 |
| Seconds per document | **8.6** | 20.0 | 18.7 |

## What we learned

1. **Tesseract + RapidOCR is the best overall.**
   - Field F1 0.961 → 0.979; wrong fields 21 → 11; missed fields 11 → 7.
   - Item rows 92.5% → 96.5%; quantities 80% → 91%.
   - The safety numbers stay at 0, at about twice the time.
2. **RapidOCR alone is the best on scans** (F1 0.987, 94 of 95 rows), and weaker on photos.
   - **Photos:** it has no orientation check of its own, so upside-down photos fail, and it reads
     each page once, so there is no vote.
   - **Scans:** inside the combination, the scans get *worse* than with RapidOCR alone (0.936 vs
     0.987). Its one vote is outvoted by up to six Tesseract views.
   - **Next lever:** a higher weight for the second engine's vote.
3. **Its 102 retakes are a policy effect, not bad reading.** Words read once are marked
   `single_view`, and the readability check treats every single-view number as uncertain. A
   RapidOCR-only setup would need its own policy.
4. **Two adapter bugs found and fixed, with tests:**
   - RapidOCR keeps call options between calls, so after one line crop, pages were read
     without text detection;
   - a page with nothing detected returned an object with no boxes.

## Vote weight (follow-up, same day)

RapidOCR's vote counted as 1, 2 or 3 Tesseract views (`DOCUMIND_OCR_VOTER_WEIGHT=2 python
experiments/E25-ocr-bakeoff/run.py tesseract+rapid`; reports `output/report_tesseract+rapid_w2.json`
and `_w3.json`).

| 104 documents, Tesseract + RapidOCR | Weight 1 | **Weight 2** | Weight 3 |
|---|---|---|---|
| Field micro F1 | 0.979 | **0.980** | 0.980 |
| Fields right / wrong / missed | 666 / 11 / 7 | **667 / 10 / 7** | 667 / 10 / 7 |
| Scans: field F1 | 0.936 | 0.936 | 0.936 |
| Item rows right | 1626 | **1633** | 1633 |
| Quantities right | 601 | **603** | 603 |
| Item lists verified | 84 | 84 | 84 |
| Accepted with a wrong field / items verified but wrong | 0 / 0 | **0 / 0** | 0 / 0 |
| Retake requests | 19 | 18 | 17 |

- **A higher weight helps a little and then stops:** weights 2 and 3 give the same fields.
- **Scans do not move.** Where Tesseract's views agree on a wrong reading, even weight 3 loses;
  a different combination rule would be needed, not a bigger weight.
- **Chosen: weight 2**, the smaller change that gets the gain. Recorded in ADR-0028; Tesseract +
  RapidOCR at weight 2 is now the default (Docker included).

**Afterwards** (same setup):
- **Calibrator rebuilt** on 1,133 fields read with this setup (60 invoice scans, 64 photos,
  bench-v0 dev): ECE 0.005, AUROC 0.965 (was 0.006 and 0.943 on Tesseract signals).
- **bench-v0 dev baseline:** micro F1 0.957 → 0.978, wrong-value rate 0.029 → 0.015, errors 26 →
  13, total right on all 60; 0 accepted with a wrong field, 0 items verified but wrong; median
  OCR time 7 s → 14 s.

## Limits

- Synthetic documents only. The time per document is on this laptop's CPU, three documents at
  a time.
- The weights were tested on the same 104 documents used to choose them: a dev decision.
