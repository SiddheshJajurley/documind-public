# Calibrated field confidence: design (2026-10-22)

**Goal.** Every extracted field gets a number, `confidence`, that means what it says: of the
fields given 0.9, about 9 in 10 are right. Today a field has only signals (OCR agreement 0.83,
confirmed by R-ARITH-002, read by `best_confidence`...), and nobody knows how often a value
with those signals is actually right.

**Decided before:** ADR-0008 (calibrated field confidence; proposed) and decision M-7
(inferred values are never auto-accepted). The research survey ranks calibration 4th: fit on
dev only, report reliability and ECE, set thresholds with bootstrap intervals.

## What is predicted

P(the value is right | the value was extracted), for each field that has a value. Missing
fields have no confidence: there is nothing to trust.

## Features: only what the extraction already knows

| Group | Features |
|---|---|
| OCR | lowest and mean agreement of the value's words; read by an uncertain method (`best_confidence`, `medoid`, `single_view`, `recovered`, `reread`); exact text layer |
| Rules | confirmed by R-ARITH-001 / 002 / 003, R-TAX-001, R-DATE-003; number of failed rules involving the field |
| Reading notes | `no_decimal_separator`, `decimal_point_restored`, `label_read_approximately`, `ambiguous_amount`, `chosen_by_layout`; status `inferred` |
| Label | strength; value right of the label or below it |
| Page | reading path (text, scan, photo); text height; share of uncertain numbers; the photo verdict |
| Field | which field (one-hot) |

## Model: logistic regression, written here (NumPy)

- **Logistic regression** with L2 regularisation, fitted by Newton's method (IRLS). It is about
  40 lines, so every step can be read and explained. No new dependency.
- **Isotonic regression** (pool-adjacent-violators) is fitted as the comparison. It is more
  flexible, but needs more data than we have per field.
- **The fitted model** is a small JSON file, `documind/calibration/field_confidence.json`: the
  feature names, the weights, the training data's hash, and the date. It is rebuilt by a
  script, never edited by hand.

## Data: never the frozen test split

- **E15 invoices:** 60 degraded invoices from cached OCR (6 damage types).
- **E19 photos:** 64 receipt photos from cached OCR (8 scenarios, including far, blurry and two
  receipts).
- **bench-v0 dev:** 40 scans and photos; their OCR is cached on the first run.

That is about 160 documents and roughly 1,200 fields with a value. **Wrong values are rare**
(tens, not hundreds), which is good news for the product and bad news for fitting. The report
says so, and shows intervals.

## How it is checked

- **Grouped 5-fold cross-validation:** a document and all its copies stay in one fold. Each
  field's confidence comes from a model that never saw its document.
- **Reported:**
  - reliability diagram (10 bins) and ECE, the expected calibration error;
  - Brier score and AUROC: can confidence tell right from wrong?
  - risk–coverage: at each threshold, how many fields are kept, and how many of those are
    wrong.
- **All with bootstrap 95% intervals** over documents.
- **Compared against the plain rule** ("confirmed, or OCR agreement ≥ 0.75") at the same
  coverage, to show whether calibration adds anything.

## How it is used

1. **Output:** each field in the JSON gets `confidence` (0–1, or null when there is no value)
   and the calibrator's version.
2. **Review page:** the pop-out shows "about 97% likely right"; low-confidence fields sort
   first; the "Check" pill shows the number.
3. **Evaluation harness:** reports ECE and the reliability table for every run.
4. **Decisions are not changed by default.** The accept/review rules stay as decided (ADR-0025,
   0026, 0027, M-7). A deployment *may* set `min_confidence` so that a field below it always
   goes to review: an extra safety net, never a way to skip one.

## Limits stated up front

- All data is synthetic. Confidence learned here describes these generators and photo
  conditions, and must be re-fitted on real, reviewed documents.
- The correction store is the natural source of real labels later.
- With few wrong values, the upper end (0.95–1.0) is measured with wide intervals; the report
  shows them rather than hiding them.
