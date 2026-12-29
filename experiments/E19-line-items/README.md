# E19: line items

**Question.** Line items not adding up (R-ARITH-001) was the most common reason for a review in
E18. Can line-item reading be made reliable enough that correct documents stop going to review,
without ever claiming wrong items are right?

**Setup** (2026-10-22)
- **Documents:** the same as E18. 60 degraded invoices (E15's cached OCR) and 64 receipt photos
  (8 scenarios × 8).
- **Truth:** the generators now record their true items (`SyntheticInvoice.items`,
  `SyntheticReceipt.items`).
- **Before and after on identical OCR tokens:** the photo OCR is cached
  (`output/photo_tokens.json`). The "before" numbers come from a scratch copy of the package
  with the old line-item logic restored, run on the same tokens.
- **Reproduce:** `python experiments/E19-line-items/run.py --label after` (seconds once the
  cache exists). Design: [docs/LINE_ITEMS_DESIGN.md](../../docs/LINE_ITEMS_DESIGN.md).

## Results (items optional)

Measured before your decision, with `line_items_required=False` (`output/report_after.json`).
The default is now items required: see the last section.

| | Invoices before | Invoices after | Photos before | Photos after |
|---|---|---|---|---|
| Row recall (true rows found) | 0.670 | **0.967** | 0.872 | 0.872 |
| Row precision | 0.953 | 0.967 | 0.919 | 0.920 |
| Documents with every row exact | 31/60 | **53/60** | 31/64 | 31/64 |
| R-ARITH-001 pass / fail / not evaluated | 31 / 27 / 2 | 51 / 9 / 0 | 31 / 32 / 1 | 31 / 18 / 15 |
| **Accepted** | 29 | **54** | 19 | **30** |
| Items `verified` | — | 46 | — | 29 |
| **Accepted with a wrong header field** | 0 | **0** | 0 | **0** |
| **Items verified but wrong** | — | **0** | — | **0** |

Across both parts, with items optional, accepted documents went from 48 to 84 of 124, and nothing was accepted with
a wrong field. With 0 errors in 84 accepted documents, the 95% upper bound (rule of three) on
the silent-error rate is now about 3/84 ≈ 3.6%.

## What each change did

1. **Robust line grouping** made most of the invoice gain. One garbage "quantity" token, seven
   rows tall, used to glue three rows into one, and the merged row was dropped. With grouping
   by the median band, invoice row recall went from 0.670 to 0.952 on its own.
2. **Description = the run of closely spaced words.** "pack of 12" had been put in the Qty
   column. The new comparison against the true items exposed this on clean invoices.
3. **Split amounts joined** ("592" "96" → 592.96, noted): recall 0.952 → 0.967.
4. **Blaming the right field** made the photo gain. On receipts, item rows are lost to OCR
   (recall stays 0.872), but the subtotal is confirmed by total = subtotal and by the VAT rate.
   A failed item sum now marks the items `unverified` instead of sending a correct subtotal to
   review.
5. **Unreadable rows kept:** 15 photos have a row whose amount OCR mangled ("$.57", "S.2k").
   R-ARITH-001 is now "not evaluated" for these instead of "fail". That is more honest, but it
   neither adds nor removes reviews.

## Problems found along the way and fixed

- A lone shadow fragment ("as", "re") became an "unreadable row" and blocked a correct receipt's
  sum. Fix: an unreadable row needs a word of 3 or more letters and something at the amounts'
  right edge.
- Garbled quantity lines ("2x ay 1.92") were taken as item rows. Fix: a line that starts like
  "2 x 6.88" is never an item row.
- Each fix was checked against the before run, so the photos lost no exact documents (31 = 31).

## Limits

- Photo row recall did not improve (0.872). Rows are lost in OCR, not in line grouping. The
  next lever is OCR on the item rows (E17-style recovery of the amount column), not more rules.
- 2 of the 15 unreadable-row photos are false: one fragment from the second receipt, and one
  row split in two. Both only cost a review.
- Under the default (items required, below), photos gain nothing: their items rarely verify.
- Synthetic layouts only: one-line items, no discounts, no wrapped descriptions.

## With line items required (the default since ADR-0025)

You decided that unverified items send a document to review (`line_items_required=True`).
Rerun on the same tokens (`--label required`):

| | Before this work | Items optional | **Items required (default)** |
|---|---|---|---|
| Invoices accepted | 29/60 | 54/60 | **45/60** |
| Photos accepted | 19/64 | 30/64 | **19/64** |
| Accepted with a wrong header field | 0 | 0 | **0** |
| Items verified but wrong | — | 0 | **0** |

- Every accepted document now has verified items.
- The top review reason is `line_items_unverified` (14 invoices, 20 photos).
- 0 errors in 64 accepted documents puts the 95% upper bound at about 3/64 ≈ 4.7%.
- The invoice gain comes from the extraction fixes. The photo gain under "items optional" came
  from the policy, so it is gone. Photos improve only once their item rows are read better
  (re-reading the amount column, E17-style).
