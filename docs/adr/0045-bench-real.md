# ADR-0045: bench-real, public data from others: the Phase 5 baseline, and a first honest look

- **Status:** Accepted (your decision, 2026-10-29: "yes go ahead", the recommended options:
  downloads, pyarrow, the test split run at Phase 5's end once per system, side by side)
- **Date:** 2026-10-29

## Decision

- **bench-real** (design: docs/REAL_DOCUMENTS_CHECK_DESIGN.md; builder: `scripts/make_bench_real.py`;
  records: `eval/datasets/*/dataset.yaml`):
  - **CORD v2**, real Indonesian receipts: dev 100 (its validation split), test 100 (its test
    split), train 800 reserved for Phase 5.
  - **FATURA**, invoices from 50 templates by others, split by template (seed 20261029): 30
    templates for Phase 5 training, dev 10 × 5 images, test 10 × 10 images.
  - dev 150 files, test 200 files.
- **Labelled fields only:** gold lists `scored_fields`. CORD labels total, subtotal, tax and item
  rows; FATURA labels supplier, number, dates, currency, subtotal, tax and total.
  Conversion rules:
  - rupiah amounts are whole numbers, and an ambiguous form is never guessed;
  - FATURA's label words are cut away;
  - "$" alone is not scored.
- **The test split is frozen** (`FROZEN`, 9902d83d…) and has never been run. It runs **once per
  system at the end of Phase 5**: today's CPU rules and each RTX 4060 model, side by side, with
  the same harness.
- Checks:
  - building twice gives the same bytes;
  - no FATURA template or CORD receipt appears in two splits, and none of the Phase 5 training
    templates appears in dev or test;
  - 3 converted labels were checked against their images by eye (all right), plus coverage counts.

## First look: dev, as is (2026-10-29, 1,214 s, same settings as bench-v1)

| | CORD (real receipts) | FATURA (unseen templates) |
|---|---|---|
| Documents | 100 | 50 |
| Accepted | 0 | 0 |
| **Accepted wrong** | **0** | **0** |
| Routed to the right type | **0** (all `unknown`) | 37 |
| Fields right / labelled | total 52/96, subtotal 38/66, tax 8/46 | date 50/50, due date 40/40, currency 31/31, number 46/50, total 35/50, supplier 16/40, **subtotal 0/35, tax 0/20** |
| Wrong values (all reviewed) | 33 | 16 |

Overall micro F1 0.711.

**Nothing was accepted, so nothing wrong was accepted.** That is safe, and it also shows how far
the system is from useful on these documents. 126 of the 150 were sent back as photos to retake.

**Why, from the report:**
1. **The photo pipeline judges these images as bad photos.**
   - `document_cut_off` appears 85 times and `document_outline_not_found` 23 times.
   - CORD receipts are held in a hand or fill the frame; FATURA images are page renders with no
     background at all. The pipeline expects paper on a background.
   - FATURA's images are about 72 DPI (595×841 pixels): `marginal_resolution` (23) and
     `insufficient_resolution` (13).
2. **Indonesian amounts.**
   - "20.000" (twenty thousand) is read as 20, and "61.500" as 61.5. This is a locale question,
     like the date order.
   - Totals are also confused with cash or card lines ("100000" for a 20000 total).
3. **Labels we don't know:**
   - CORD: "PB1" (Indonesian tax), service charges (the total is not subtotal + tax), Indonesian
     receipt wording, which is why routing gives `unknown`;
   - FATURA: `SUB_TOTAL` printed with an underscore, `TAX:VAT (3.22%)` written as one token,
     "BALANCE DUE".
4. **Suppliers:** FATURA's seller name is often not the largest text at the top (a logo or company
   banner is). 15 of the 40 are wrong.
5. **Line items:** 4 lists were marked verified but do not match the gold. All 4 are CORD
   receipts sent to retake. The extra rows are `0.00` or small amounts the gold leaves out (CORD
   nests sub-items, which the conversion drops). This is a gold-format limit to fix before Phase
   5, not a silent error.
6. **Confidence on real data:** ECE 0.075, AUROC 0.809; at 0.925, 3.6% of the fields kept are
   wrong. The calibrator was trained on synthetic data only.

## Consequences

- **This is the baseline Phase 5 must beat:** field accuracy on real receipts and on unseen
  templates, at 0 accepted wrong. A fine-tuned layout model (LiLT) or small vision-language model
  is aimed exactly at points 2–4.
- **Fixes that need no GPU, each tuned on dev only, then measured again on dev:**
  - images that are scans, not photos, should not be judged on their outline;
  - an amount locale setting (`DOCUMIND_DECIMAL`, like the date order);
  - label words for "SUB_TOTAL", "TAX:VAT" and "BALANCE DUE";
  - CORD's sub-item rows in the gold.
  These are your call. They also move the CPU baseline that Phase 5 compares against, which is
  fine: the comparison is made on the test split at the end, with whatever each system is then.
- The data stays in `var/datasets` (CC BY 4.0, attribution in the dataset records). The CORD
  train split (1.8 GB) is downloaded in Phase 5.
