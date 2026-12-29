> Update 2026-10-28: retrained for the Phase 6 types, threshold unchanged (ADR-0041).

# ADR-0037: Fields below 0.925 calibrated confidence go to review; the frozen test is run once

- **Status:** Accepted (your decision, 2026-10-27: "choose the confidence threshold on dev with the
  0.5% target, then run the frozen bench-v0-test once")
- **Date:** 2026-10-27

## Context

- Each field carries a calibrated confidence (E24), but it was only reported, never used.
- bench-v0's test split (60 documents) had never been opened: the reported accuracy so far was
  all on dev, the data the system was built against.

## Decision

1. **The calibrator was rebuilt on today's pipeline** (Phases 3-4 changed the pipeline since the
   22 October build): dev only, 1,133 fields (60 damaged scans, 64 receipt photos, bench-v0 dev),
   19 wrong. Cross-validated: ECE 0.005 [0.003, 0.011], AUROC 0.965 [0.932, 0.992]. Version
   `field-confidence-20261027-tesseract+rapid-w2`.
2. **Threshold 0.925** (`ExtractionSettings.min_field_confidence`): the lowest threshold whose kept
   fields are wrong at most 0.5% of the time on the cross-validated predictions. On dev it keeps
   97.5% of fields at 0.45% error (95% CI 0.10-0.87%), and sends 14 wrong and 14 right fields to
   review. A field below it gets `low_field_confidence`.
3. **The frozen test was run once** (`eval run --final`, logged in `var/eval-runs.log`,
   2026-10-27T10:12Z), after every change that can affect a decision. Report:
   `eval/baselines/bench-v0-test.md` / `.json`.

## Results on the frozen test (60 documents never used in development)

| | dev (bench-v0-dev) | **test (bench-v0-test)** |
|---|---|---|
| Field micro F1 | 0.978 [0.966, 0.990] | **0.985 [0.972, 0.995]** |
| Wrong-value rate | 0.015 | **0.011** |
| Accepted | 20 of 60 (all text-layer PDFs) | **20 of 60** (all text-layer PDFs) |
| **Accepted with a wrong field** | 0 | **0** (95% upper bound 15%, rule of three, 20 accepted) |
| Line items verified but wrong | 0 | **0** |
| Line items: documents all rows exact | 52 of 60 | **56 of 60** |
| Calibration: ECE / AUROC | 0.005 / 0.980 | **0.005 / 0.991** |
| Threshold 0.925: fields kept, wrong among them | 98.0%, 1 | **98.3%, 1 (0.2%)** |
| By path: text layer / scan / photo F1 | 1.000 / 0.936 / 1.000 | **1.000 / 0.956 / 1.000** |

The test numbers are at least as good as dev: the system did not overfit its development data
(both splits come from the same generators, so this says nothing yet about real documents).

## Consequences

- The test split is now **spent** for this version: any further tuning makes its numbers optimistic.
  Honest numbers on later changes need a new frozen set (bench-v1), ideally with real documents.
- The rule-of-three bound (15%) is wide because only 20 documents are accepted: zero silent errors
  in 20 is evidence, not proof. Tightening it needs more accepted documents, i.e. more data.
- The threshold adds `low_field_confidence` mostly to supplier names that were already in review;
  it did not change any accept decision on dev or test.
