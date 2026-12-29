# ADR-0066: Receipts stay reviewed: no proven bar from all of CORD; phone retakes are justified

- **Status:** Accepted
- **Date:** 2026-11-11

## Context

After ADR-0064 and ADR-0065, two things keep real receipts from being accepted or reviewed
smoothly:

1. **No proven confidence bar for `receipt_ocr`** (ADR-0062: best 95% bound 0.95% against the
   0.5% target, with 300 CORD train receipts). ADR-0062 said: with more labelled receipts,
   "`receipt_ocr` may get a bar".
2. **Phone receipts ask for a retake often** (bench-wild dev: 62 of 100). Is that too often?

## What was measured (train and dev data only; WildReceipt for evaluation only)

### 1. All CORD train receipts

All 799 usable CORD **train** receipts were read (one skipped: its labels have a shape the gold
builder cannot read). The calibrator was refit as ADR-0062 does
(`var/calibration/adr66-all-cord-report.log`):

| Domain | ADR-0062 model (300 receipts) | Refit with 799 receipts |
|---|---|---|
| receipt_ocr | 968 fields, 87 wrong; no bar (best 0.95%) | 1,463 fields, 215 wrong; **no bar (best 0.84%)** |
| invoice_ocr | bar 0.9926 (0.42%) | **bar lost (best 0.51%)** |
| text_layer | bar 0.9952 | bar 0.9948 |

One model serves every domain, so the extra receipt rows moved the invoice proof just over
the line. A **receipt-only** model, cross-validated with three different fold splits, did not
prove a bar either: best bounds 1.08%, 0.92%, 0.89% (AUROC 0.93).

To prove 0.5% with even 2 wrong fields among those kept takes about 1,250 kept fields. All of
CORD's train receipts give 1,463 fields in total, 215 of them wrong. The labelled receipts
available here cannot prove it.

### 2. Phone-receipt retakes (bench-wild dev, ADR-0064's run)

| Decision | Receipts | Gold fields read right | Total read right | Every field right |
|---|---|---|---|---|
| retake_photo | 62 | 89 of 208 (**43%**) | 15 of 46 (33%) | 6 |
| human_review | 38 | 91 of 133 (68%) | 26 of 31 (84%) | 5 |

The receipts asked to be retaken are read much worse. At most 6 of 62 retakes were
unnecessary (every field right). Sending them to review instead would accept nothing (no
receipt bar) and give the reviewer worse readings.

## Decision

- **No model change.** The ADR-0062 model stays in production; `CORD_TRAIN` stays 300 in
  `scripts/build_calibration.py`, so the committed model is reproducible. The 799 receipts stay
  cached (`var/calibration/<setup>/v2/cord_train.jsonl`) for the next attempt.
- **No change to retakes.** `document_cut_off` (69 documents) and `numbers_unreadable` (46)
  pick out receipts the system reads badly.
- Receipts read by OCR keep going to review; text-layer receipts are accepted as before.

## Rationale

The 0.5% target is a promise to the user (ADR-0037). Lowering it, or taking a bar the data
cannot prove, would break it silently. A refit that costs invoices their proven bar is a loss
on the documents that matter most here.

## Consequences

- The project is complete for the CPU path: invoices (text layer and scans) are accepted
  when proven; receipts and other OCR'd documents are read and sent to review with their
  fields prefilled.
- What would change it, in order of likely effect:
  1. **More labelled receipts**, from real use: each approved review is a labelled receipt.
     About 2,000 receipts would be needed. `review_events` already records them.
  2. **A better receipt reader** (Phase 5: the tagger fine-tuned on the GPU laptop, ADR-0047
     and ADR-0061). Fewer wrong fields among the confident ones makes the proof cheaper.
  3. A per-domain model, so receipt rows cannot move the invoice proof. This is needed before
     any refit with more receipts; the experiment above shows it is not enough alone.

## Reconsider when

- 2,000 or more approved receipt reviews exist: export them as training rows and refit with a
  per-domain model.
- The tagger (Phase 5) is trained: rerun the receipt-only experiment
  (`experiments/E33-rules-and-receipts/receipt_only.py`) on its outputs.

## Validating experiment

Rerun the receipt-only cross-validation after either change. A best 95% bound at or below 0.5%
with the invoice bar kept means this ADR is superseded.
