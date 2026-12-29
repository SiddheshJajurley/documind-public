# E32: field confidence for the Phase 6 document mix

**Question.** The field-confidence model (ADR-0037) was trained on invoices and receipts. On
bench-v1 dev it no longer fit (ECE 0.020, AUROC 0.834, 1.9% wrong among fields kept at 0.925,
target 0.5%). Retrained on dev data that includes credit and delivery notes, does 0.925 meet the
target again? Design: [docs/RECALIBRATION_DESIGN.md](../../docs/RECALIBRATION_DESIGN.md).

**Setup** (2026-10-28): `python scripts/build_calibration.py`. Same OCR setup (tesseract+rapid-w2),
same logistic regression, grouped 5-fold cross-validation (a file's documents and a document's
copies in one fold). New features: a "which field" feature for the four new fields, the document
type, and R-QTY-002 as a confirming rule. Training rows: the E15 scans, E25 photos and bench-v0 dev
as before, plus bench-v1 dev **without its hostile files** (your decision). No test data read.

## Results (cross-validated: each field scored by a model that never saw its document)

| | Old model (1,133 fields) | New, hostile files in (2,563) | **New, hostile files out (2,483)** |
|---|---|---|---|
| ECE | 0.005 | 0.010 | **0.008** [0.005, 0.013] |
| AUROC | 0.965 | 0.869 | **0.980** [0.967, 0.991] |
| Lowest threshold with ≤ 0.5% wrong kept | 0.925 | 0.957 (invoices: none) | 0.838 |
| **At 0.925**: wrong among kept | 5 of 1,105 | — | **5 of 2,350 (0.21%)** |

At 0.925, per type (hostile files out):

| Type | Fields | Kept | Wrong kept | Rate |
|---|---|---|---|---|
| Invoice | 1,229 | 1,146 | 2 | 0.17% |
| Receipt | 754 | 748 | 1 | 0.13% |
| Credit note | 276 | 266 | 1 | 0.38% |
| Delivery note | 224 | 190 | 1 | 0.53% |

**0.925 stays** (it meets the target with room; 0.838 would also meet it, but lowering the bar
was not the question). 4 of the 5 wrong fields kept are document numbers read by OCR, which go to
review anyway (ADR-0026).

**Why the hostile files are left out.** With them in, 8 of the 11 wrong fields above 0.957 came
from tampered text layers: amounts, dates and numbers changed consistently, even passing the
arithmetic. No reading feature can tell; confidence on them ranks no better than chance (AUROC
0.51). The text-layer cross-check catches them (ADR-0029), after confidence is computed, and sent
every one to review. Kept in, they forced the threshold up to 0.957 (235 right fields to review
instead of 34) and invoices still missed the target.

**bench-v1 dev baseline, rerun with the new model:** 105 of 213 accepted (unchanged), **0 accepted
wrong**, micro F1 0.949. In the harness's in-sample calibration (1,430 fields, hostile files
included): 11 wrong kept at 0.925, of which 10 are the hostile files' and 1 the rest's.

**Biggest weights:** agreement between OCR views (+2.3), receipts (+1.7), a failed rule (-1.6),
the delivery address (-1.4), a page judged hard to read (-1.4), confirmed by a rule (+1.2).

## Limits

- The four new fields have few wrong examples (delivery address 5, order reference 2): their
  weights are rough.
- Synthetic documents only; the frozen bench-v1 test (end of Phase 6) checks it on documents and
  layouts it never saw.
- The old model is kept in `var/calibration/field_confidence-2026-10-27.json`, the hostile-included
  one in `var/calibration/field_confidence-e32-with-hostile.json`.
