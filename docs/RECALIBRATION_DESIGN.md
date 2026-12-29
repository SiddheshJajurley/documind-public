# Recalibrating field confidence for the Phase 6 document mix (experiment E32)

**Status:** done (2026-10-28, ADR-0041, experiments/E32-recalibration). Hostile files left out
(your decision); 0.925 kept: 0.21% wrong among fields kept, cross-validated.

## The problem, in plain words

Every field DocuMind outputs gets a **confidence**: the probability that the value is right. A
small model (logistic regression, ADR-0037, docs/CALIBRATION_DESIGN.md) turns facts about the
field (did every OCR view agree, did an arithmetic rule confirm it, was it read from a text layer,
which field is it) into that probability. Fields below **0.925** go to review.

It was trained on invoices and receipts only (bench-v0 dev, the E15 scans, the E25 photos). On
bench-v1 dev it no longer fits:

| | bench-v0 dev (trained on) | bench-v1 dev |
|---|---|---|
| ECE (how far confidence is from the real hit rate; 0 is perfect) | 0.005 | 0.020 |
| AUROC (how well it ranks right above wrong; 1 is perfect) | 0.965 | 0.834 |
| Wrong among the fields kept at 0.925 (target ≤ 0.5%) | 0.2% | **1.9%** (27 fields) |

No wrong field was accepted: other rules sent those documents to review. But the threshold is
meant to be a safety net of its own, and on the new mix it is not.

**Why.** The model has never seen the new fields. The delivery address, order reference, original
invoice number and total quantity have no "which field" feature, so they all get the same baseline,
and the new confirming rule (R-QTY-002: quantities add up) is not a feature either. A delivery
address read by OCR ("Oakfield Vetermary Clinic") is very different from a total confirmed by
arithmetic, and the model cannot tell them apart.

## What changes

1. **Features** (`calibration/model.py`):
   - a "which field" feature for each new field: `original_invoice_number`, `order_reference`,
     `delivery_address`, `total_quantity`;
   - R-QTY-002 and R-CRN-001 as confirming-rule features;
   - the document type (credit note, delivery note, other...) as a feature: the same field can
     behave differently on another type.
   Nothing else: the model stays small and readable.
2. **Training data: dev only.** The current sources (E15 scans, E25 photos, bench-v0 dev) **plus
   bench-v1 dev** (213 documents, about 1,430 fields with a value, 37 of them wrong). Never
   bench-v1 test, never the held-out layouts (they exist only in test).
3. **Honest measurement: grouped cross-validation.** bench-v1 dev is now training data, so scoring
   the model on it directly would flatter it. As before: split the documents into 5 folds (every
   copy of a document, and every document of one file, in the same fold), train on 4, predict the
   5th, repeat. ECE, AUROC and the threshold are computed on those held-out predictions only.
4. **Threshold:** the same rule you set in Stage 4.2: the lowest threshold whose kept fields are at
   most **0.5% wrong**, on the cross-validated predictions. If 0.925 still meets it, it stays;
   otherwise the new value replaces it, and I report how many more fields go to review.
   I also report it **per document type**: if one type needs a much higher bar, you decide whether
   to keep one threshold or use one per type.
5. **Then:** rerun the bench-v1 dev baseline with the new calibrator (it changes outputs, so the
   baseline must be redone), and check the accepted-wrong count is still 0.

## What it costs

- One pipeline pass over bench-v1 dev to cache its outputs with their features (about 14
  minutes), plus the existing caches (no rerun needed: same OCR setup).
- The dev baseline rerun (about 14 minutes).

## What it does not do

- It does not touch the frozen bench-v1 test, which still runs once at the end of Phase 6. The
  test run will show whether the recalibration holds on documents it never saw, the held-out
  layouts included.
- It does not make wrong fields right; it only makes the confidence honest, so the threshold sends
  the doubtful ones to review.
- The old calibrator is kept (`var/calibration/*-2026-10-27`) to compare against.

## Decisions for you

1. Add bench-v1 dev to the training data (recommended), or train on it only (simpler, but forgets
   the scans and photos the model knows).
2. If one document type needs a much higher threshold: one threshold for all (simpler, sends more
   to review), or one per type.
