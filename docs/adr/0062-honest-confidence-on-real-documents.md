# ADR-0062: Field confidence learns from real documents and proves its bar per domain

- **Status:** Accepted (your decision, 2026-11-06: "Yes: build fixes 5–6 with both
  recommendations (OCR 300 CORD train + 120 FATURA train; per-domain proof or review). Keep the
  laptop awake and log everything.")
- **Date:** 2026-11-10

## Context

On real documents the calibrated field confidence was too high. Among the fields it kept at
0.925, 8.6% were wrong on CORD, 3.6% on FATURA and 17.8% on phone receipts, against a 0.5%
target. Three causes: an agreement feature that counts a view that missed a word as a
disagreement, training on synthetic pages only, and one bar for every kind of page. Design:
[CALIBRATION_REAL_DESIGN.md](../CALIBRATION_REAL_DESIGN.md), Part C fixes 5 and 6 of
[ACCURATE_LIGHT_DESIGN.md](../ACCURATE_LIGHT_DESIGN.md).

## Alternatives

| Option | For | Against |
|---|---|---|
| Keep one bar (0.925), retrain on real data only | Simple | One bar cannot hold 0.5% on both clean text layers and thermal receipts |
| Hand-set a bar per domain | Quick | A typed threshold, not learned; nothing proves it |
| **A learned bar per domain, proven at 95%, else review** | Each bar is shown by data to hold the target; an unproven domain is honest about it | Receipts and other OCR stay in review until their data prove a bar |

## Decision

- **New features** (`calibration/model.py`, filled through `Evidence.of` from the OCR):
  - `seen_min`, `seen_mean`: agreement among the views that read the value; a view that missed
    it abstains (ADR-0059).
  - `engine_disagrees`, `engine_missed`: the second OCR engine (RapidOCR, a voter) read the word
    differently, or not at all (`ConsensusWord.engine`).
  - `domain:<domain>`, one of `text_layer`, `invoice_ocr` (credit and delivery notes too),
    `receipt_ocr`, `other_ocr` (`domain_of`).
- **Real training data** (`scripts/build_calibration.py`): 300 CORD train receipts and 120
  FATURA train invoices (4 per template), OCR cached and resumable in
  `var/calibration/<setup>/v2/`, with the synthetic sets as before: 3,506 fields, 186 wrong.
  `cord-train-3-092` is skipped: its gold subtotal is a list.
- **A proven bar per domain:** for each domain, the lowest cross-validated confidence at which
  the Clopper–Pearson 95% upper bound of the error among kept fields is at most 0.5%. It is
  stored in `field_confidence.json` as `thresholds`. A domain with no such bar gets `null`.
- **Use** (`extract._confidence_review`): the bar is the setting (0.925), raised to the domain's
  threshold; a domain with `null` has bar 1.01, so all its fields go to review
  (`low_field_confidence`). A calibrator without `thresholds` keeps the old behaviour.

## Rationale

The proof is per domain because the error rates differ by 10 times between domains. A single
bar either rejects clean text layers or passes bad receipts. Asking for an upper bound, not the
observed rate, means a domain with few fields cannot pass by luck.

## Consequences

**The learned bars** (`var/logs/2026-11-07_build-calibration-3.log`):

| Domain | Fields | Wrong | Bar | Kept | Wrong kept | 95% upper bound |
|---|---|---|---|---|---|---|
| text_layer | 996 | 0 | 0.9952 | 996 | 0 | 0.30% |
| invoice_ocr | 1,286 | 65 | 0.9926 | 712 | 0 | 0.42% |
| receipt_ocr | 968 | 87 | none (best bound 0.95%) | | | |
| other_ocr | 256 | 34 | none (best bound 1.9%) | | | |

Cross-validated on the training rows: ECE 0.008, AUROC 0.97.

**Held out, dev splits, threshold 0.925 for comparison:**

| Set | ECE | AUROC | Wrong among kept |
|---|---|---|---|
| bench-real dev (CORD + FATURA) | 0.074 → **0.033** | 0.74 → **0.91** | 6.4% → **2.8%** (coverage 0.69 → 0.78) |
| bench-wild dev (phone receipts) | 0.261 → **0.083** | 0.82 → **0.86** | 22.4% → **7.0%** |
| bench-v1 dev (synthetic) | 0.010 → 0.009 | 0.83 → 0.82 | 0.8% → 0.8% |

- **Decisions:** bench-v1 dev keeps exactly the same 105 accepts and 0 accepted with a wrong
  field. bench-real and bench-wild dev accept nothing, as before. No document is newly accepted.
- **Receipts are still reviewed by design.** Their bound (0.95%) is about twice the target; more
  real receipt data, or a better receipt reader, is what can unlock them.
- **Runs interrupted by sleep:** the laptop slept from 2026-11-07 to 11-10 during the checks, and
  Tesseract timed out on 5 bench-v1 and 3 bench-wild documents. Rerun alone on 2026-11-10,
  all 8 got the same decision as before the change, and the 5 bench-v1 ones the same errors,
  so bench-v1 dev micro F1 stays 0.952 (`var/logs/2026-11-10_bench-*-rerun*.log`).

- **Tests:** three tests asserted that an OCR'd receipt, or a bare page of unknown type, had no
  review reason but the one under test. Those domains have no bar now, so their fields also say
  `low_field_confidence`; the tests now check only the reason under test. Full suite: all pass
  (`var/logs/2026-11-10_tests-fix56-2.log`).

**Code-review findings not applied:**
- The bars are proven on cross-validated scores, while production uses the model refitted on
  all rows. The held-out dev runs above are the check that this holds.
- Words recovered by the second engine alone should say `engine = "missed"` for the first
  engine; today they carry "". This needs a cache rebuild; it is a follow-up.

## Verified facts relied on

ADR-0037 (the 0.5% target), ADR-0059 (seen agreement), ADR-0061 (RapidOCR as a voter).

## Reconsider when

- More real receipts are labelled (CORD train beyond 300, or new sources): rerun
  `scripts/build_calibration.py`; `receipt_ocr` may get a bar.
- The OCR setup changes (engines, weights): the cache key changes and the model must be rebuilt.

## Validating experiment

The frozen test splits (bench-real test, bench-wild test), run once: any accepted field that is
wrong, in a domain with a bar, shows the proof does not hold.
