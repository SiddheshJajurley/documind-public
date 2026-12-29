# Design: "numbers unreadable" on real photos

**Status:** built: part 1 ADR-0058, part 2 ADR-0059 (2026-11-05). Follow-up: a learned
sharpness check (ADR-0059). Follows the phone-photo fixes
(ADR-0054 to ADR-0057). Measured on the cached OCR of bench-wild dev (100 phone photos) and
bench-real dev (100 CORD receipt photos). WildReceipt is only measured, never learned from.

## What the rule does today

`ocr/readability.py` sends a photo to **retake** when more than 30% of its words containing a
digit are *uncertain* (`retake_uncertain_share = 0.30`). A word is uncertain when its OCR
agreement is below 0.75, or when it was settled by "best confidence", a character vote or one
view only. Both numbers were set on **synthetic** photos (E16, E25), not real ones.

## What it does on real photos (measured)

| | bench-wild dev (phone photos) | CORD dev (receipt photos) |
|---|---|---|
| Photos over the 30% line | 81 of 100 | 89 of 100 |
| Median share of uncertain numbers | 0.70 | 0.91 |
| **"Uncertain" amounts that are right** | **93.1%** (669) | **92.6%** (392) |
| "Certain" amounts that are right | 93.4% (395) | 89.0% (146) |

"Right" means the amount appears in the receipt's labelled words; both datasets label every
word's text.

1. **Uncertain amounts are as often right as certain ones.** On real photos, the agreement signal
   does not tell a right number from a wrong one.
2. **The share does not find bad photos.** On bench-wild, 9 of 99 photos have fewer than 80% of
   their amounts right. As a detector of those, the uncertain share scores AUROC **0.44**, worse
   than chance. Of the 80 photos over the line, 63 have at least 90% of their amounts right.

## Why

Agreement is computed against the weight of **all** the views on the page
(`consensus._decide`: `/ total_weight`). A view that did not see a word counts as a full
disagreement. On phone photos the text is small, and some Tesseract views miss many words, so a
number that every view that saw it read the same way still gets low agreement. 139 "unanimous"
numbers on bench-wild are uncertain for this reason alone. "Best confidence" decides 1,221 of the
1,813 uncertain numbers; most of them are right (94%).

## Proposed

### 1. Now: the arithmetic decides, as for cut photos (ADR-0056)

`numbers_unreadable` stops being a retake on its own when the arithmetic confirms the total
(R-ARITH-002 or R-ARITH-001). The photo goes to **review** with `numbers_unreadable` as a reason,
and is never accepted. The other retake reasons are unchanged, because they measure the image
itself:
- no text;
- characters too small (`insufficient_resolution`);
- too blurry;
- no numbers.

Expected, from the cached OCR:
- bench-wild: 3 photos flagged only as unreadable, plus most of the 22 cut photos with a
  confirmed total, move to review: **about 20 to 25 photos**;
- CORD dev: **13** move.

Field values do not change. Nothing new is accepted, because the reason stays.

### 2. Next: learn readability from real receipts, not synthetic ones

The 0.75 and 0.30 thresholds should be learned from real photos with word labels. CORD **train**
(800 real receipt photos, every word labelled, licence CC BY 4.0) may be learned from.
- **OCR 200 CORD train photos**, about 2 hours, logged, with the laptop kept awake. Store each
  number's readings, how many views saw it, and how many agreed.
- **Compare two agreement measures** as predictors of a right number (AUROC):
  - today's (all views);
  - agreement among the views that **saw** the word.
- **Refit:**
  - `min_agreement` (field-level `uncertain_ocr`) from the better measure, at the value that
    keeps wrong numbers rare;
  - the photo-level retake share, **or drop it** if no share separates bad photos from good.
- **Check:** bench-wild dev, CORD dev and FATURA dev, with 0 accepted wrong. Then the E25
  synthetic photos, to confirm the change does not let bad synthetic photos through.

This also feeds Part C fix 5 (agreement features for calibration).

## Decisions for you

1. **Part 1** (numbers_unreadable yields to review when the arithmetic confirms the total):
   build now (recommended), or wait for part 2.
2. **Part 2** (learn the readability thresholds from 200 CORD train photos, about 2 hours of
   OCR): do it next (recommended), or keep the synthetic thresholds.
