# ADR-0053: bench-wild, real phone photos of receipts (WildReceipt), local evaluation only

- **Status:** Accepted (your decisions, 2026-11-03: "make sure to use real life receipts which
  are captured on camera"; "Add WildReceipt"; "Local evaluation only")
- **Date:** 2026-11-03

## Context

bench-real's receipts (CORD) are scans and photos of receipts from one country. We had no test
set of everyday phone photos of receipts from many shops. WildReceipt (Sun et al. 2021, released
with MMOCR) has 1,740 such photos with word boxes and key labels. It states **no licence**, in
neither the paper nor the archive.

## Decision

- **Use:** evaluation on this laptop only. Never train on it. Never commit or share its images,
  values or per-receipt outputs. Only scores go into documents like this one.
  `eval/datasets/wildreceipt/dataset.yaml` says `allowed_uses: [eval-local]`.
- **Splits:** from its 472 *test* receipts, shuffled with a fixed seed, 100 for dev and 100 for a
  frozen test split. Their manifests contain only ids, paths and file hashes. The test split's
  manifest hash is in `eval/manifests/FROZEN`, to be run once, at the end.
- **Gold:** built from WildReceipt's labelled words (`scripts/make_bench_wild.py`):
  - supplier;
  - date, only when its order is certain;
  - subtotal, tax and total;
  - item name and price rows.
  WildReceipt writes words without their spaces, so names are compared with spaces removed
  (`spaces_unreliable`).
- **Where outputs go:** `var/bench-wild/` (not committed), and the run log is in `var/logs/`.

## Consequences

The baseline, after fix 4 (commit d4e151e), on 100 dev photos, measured 2026-11-03 in 27 minutes:

| Field | Precision | Recall | F1 |
|---|---|---|---|
| Supplier name | 0.22 | 0.22 | 0.22 |
| Date (43 with gold) | 1.00 | 0.14 | 0.24 |
| Subtotal | 0.85 | 0.68 | 0.75 |
| Tax | 0.70 | 0.54 | 0.61 |
| Total | 0.80 | 0.53 | 0.64 |
| **Micro F1** | | | **0.48** (95% CI 0.42–0.53) |

- **Safety held:** 0 accepted, so 0 accepted wrong. 89 photos went to retake and 11 to review.
- **Item names on rows matched by amount:** 145 of 267 right. Word correction changed 6; 2 of
  those had been right. In one, the "right" gold keeps an annotation typo; the other is a real
  harm, where a prefix was dropped.
- **No OCR failures:** median 40 s per photo.

What the numbers say is next, in order of what they unlock:
1. **Cut-off detection is too eager on phone photos:** `document_cut_off` on 69 of 100. This is
   the same problem fix 1 addressed for CORD.
2. **Receipt routing:** 76 of 100 routed `unknown`, so the receipt-specific rules never run.
3. **Dates without a label:** 37 of the 43 gold dates are missed with nothing predicted. Receipts
   print the date alone, without "Date:". Precision is 1.00, so no date is wrong.
4. **Supplier on receipts:** the shop name is a logo or stylised top line; the rule picks an
   address line or misreads it. This is the readable-name check noted in ADR-0051.

## Reconsider when

- A licence is published: decide whether WildReceipt may be used for more than local evaluation.
- The final comparison: run `bench-wild-test` once with `--final`, next to bench-real test.

## Update 2026-11-04: after the phone-photo fixes (ADR-0054 to ADR-0057)

Full run on the same 100 dev photos:

| Field | F1 before | F1 after |
|---|---|---|
| Supplier name | 0.22 | 0.27 |
| Date | 0.24 | **0.94** |
| Subtotal | 0.75 | 0.74 |
| Tax | 0.61 | 0.59 |
| Total | 0.64 | 0.63 |
| **Micro F1** | **0.48** | **0.57** (95% CI 0.51–0.62) |

- **Routed as receipts:** 17 → 82.
- **Decisions:** retake 89 → 83, review 11 → 15.
- **Safety:** 0 accepted wrong.
- **The small amount drops** come from 2 photos whose OCR timed out while the laptop slept; they
  count as rejected.
- **The largest remaining blocker:** `numbers_unreadable` on 73 photos.

