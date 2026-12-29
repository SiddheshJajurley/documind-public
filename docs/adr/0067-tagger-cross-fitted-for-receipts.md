# ADR-0067: Train the tagger three times, so its agreement can be tested as evidence for receipts

- **Status:** Proposed (the code is built and smoke-tested; the GPU training has not run yet)
- **Date:** 2026-11-11

## Context

ADR-0066: receipts read by OCR cannot get a proven 0.5% confidence bar from the rules' evidence
alone. All 799 CORD train receipts gave a best 95% bound of 0.84%, and a receipt-only model
0.89%. One way forward it named: **a better reader** (Phase 5's LiLT tagger, ADR-0047, ADR-0061).

The tagger proposes values; it never confirms itself (ADR-0052). In **fill** mode it only fills
gaps, and those values are reviewed. So filling gaps cannot make the fields we already keep more
trustworthy. What can is the tagger as a **second, different reader**: when it finds the same
total as the rules, that is evidence, as RapidOCR agreeing was for invoice numbers (ADR-0064).

The problem: the confidence model learns from CORD train receipts, and the kit trains the tagger
on the same receipts. On a receipt it was trained on, the tagger agrees far more often than on a
new one. A bar proven on those rows would not hold in use.

## Alternatives

| Option | For | Against |
|---|---|---|
| One tagger on all CORD train; F1 only | 1 training | Cannot test the receipt bar honestly |
| One tagger on half of CORD; calibrate on the other half | 1 training | Half the data for each; the deployed tagger is weaker |
| **Cross-fitting: two half-taggers read each other's halves; a third on all of it is deployed** | Every receipt gets an honest reading; the deployed model sees all the data | 3 trainings (about 3 h of GPU) |

## Decision

Cross-fitting (your choice, 2026-11-11: "Also try receipt bar").

- **Data** (`scripts/export_training_data.py --halves`): CORD train split in two by a fixed hash
  of each receipt's key (`cord_half`; 395 and 405 receipts, no overlap), plus all FATURA. Three
  sets: all, half a, half b. FATURA is OCR'd once.
- **Agreement as evidence:** when a proposer finds the value the rules found, the field gets a
  note (`model_agrees` for the tagger), never a review reason. The confidence features gain
  `model:agrees`, `model:disagrees`, `model:filled`. The model in production has no weights for
  them, so nothing changes until a model is trained on cross-fitted rows.
- **The test** (`scripts/build_receipt_crossfit.py`): each CORD train receipt read in check mode
  by the half-model that never saw it; then a receipt-only confidence model, cross-validated
  with and without the tagger features. Is a 0.5% bar proven?
- **If proven:** the full model in production in check mode, with a receipt-only confidence model
  (receipt rows can no longer move the invoice bar, ADR-0066). All dev checks again; any
  accepted wrong field stops it. **If not:** receipts stay reviewed, and the tagger is judged on
  reading (F1) alone.

## Also changed

- **The tagger loads once, behind a lock** (`models/tagger.load`). The smoke test read three
  receipts in parallel; each started loading the model, and `transformers`' lazy imports failed
  ("cannot import name 'AutoTokenizer'"): 2 of 6 receipts were lost. With the lock: 6 of 6.
- **The kit** (`docs/PHASE5_KIT.md`): three models, ONNX export, no PyTorch in the image, and
  the test split once **for the tagger only** (the rules had theirs, ADR-0063).

## Smoke test (CPU, plumbing only)

6 CORD train receipts with the untrained smoke model as both halves: collected and proved end to
end. An end-to-end unit test checks that a tagger's agreement reaches the confidence features.

## Reconsider when

- The cross-fitted bound is close (0.5–0.6%): more receipts (approved reviews) may settle it.
- The deployed tagger differs from the half-models in kind (another architecture or data):
  its agreement is not what the half-models measured; repeat the cross-fit.

## Validating experiment

The result of `build_receipt_crossfit.py prove`, recorded here. Then, if adopted, bench-real
test once for the tagger's system: any accepted receipt with a wrong field disproves it.
