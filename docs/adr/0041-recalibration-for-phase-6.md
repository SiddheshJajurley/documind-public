# ADR-0041: Field confidence retrained for every document type; tampered layers left to the cross-check

- **Status:** Accepted (your decisions, 2026-10-28: "build E32 as designed (add bench-v1 dev to the
  training data ...)" and "Option B: leave the tampered (hostile) files out of calibration ...;
  keep 0.925 if it still meets the target")
- **Date:** 2026-10-28

## Context

The field-confidence model (ADR-0037) did not fit bench-v1 dev: 1.9% wrong among fields kept at
0.925, against a 0.5% target. It had never seen credit notes, delivery notes or their fields.

## Decision

1. Features gain the four new fields, the document type, and R-QTY-002 as a confirming rule.
2. Training data: the previous dev sources plus bench-v1 dev, **without bench-v1's hostile
   files**: a tampered text layer is consistent by design, so no reading feature can see it. That
   threat is the text-layer cross-check's (ADR-0029), which sends such fields to review.
3. **The threshold stays 0.925**: cross-validated, 0.21% of the fields kept are wrong (5 of 2,350),
   every type at or under 0.53%.

## Consequences

- Cross-validated ECE 0.008, AUROC 0.980 (was 0.834 on bench-v1 dev with the old model).
- bench-v1 dev baseline unchanged in what it accepts (105 of 213, 0 accepted wrong);
  `supplier_name:low_field_confidence` now appears in 26 reviews that had other reasons too.
- The confidence of a field from a tampered text layer is meaningless (AUROC 0.51): only the
  cross-check protects against it. A PDF whose text layer cannot be checked (no OCR engine) already
  goes to review (`text_layer_unverified`).
- Experiment E32; the frozen bench-v1 test will show whether it holds on unseen documents.
