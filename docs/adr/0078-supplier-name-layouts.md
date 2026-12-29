# ADR-0078: The supplier is not the logo and not the buyer

- **Status:** Accepted (deployed 2026-12-23)
- **Date:** 2026-12-23

## Context

The improvement plan proposed remembering, per supplier, where the total, tax and dates are
printed. Measured first, on the 900 cached FATURA train invoices (30 layouts, 30 each):

- amounts and dates: none wrong; 5 totals missed;
- document numbers: 12 wrong and 26 missed, mostly misread by OCR;
- **supplier names: 164 of 630 wrong**, 150 of them in five layouts that fail every time.

So there is nothing for a position memory to fix in amounts and dates. The supplier rule is what
fails, and it fails the same way per layout.

## Decision

In the header rule of `extraction/document_fields.py`:

1. A tall logo no longer widens the column that is searched for contact lines, and one that
   reaches below the header no longer ends the search.
2. A contact key beside the name ("Fernandez PLC  Address:29 Gary Village") counts like one under
   it.
3. The lines under "Bill to:" (or "Ship to:", "Buyer"...) are the buyer's, never the supplier.
4. A second column counts when a contact key is under it. A number is not enough: with the
   looser test, "Qty" became the supplier of 14 bench-v1 documents.
5. A name of one or two letters loses to a longer one that also has contact lines.

No position memory is built. Suppliers people confirmed are still remembered (ADR-0064).

## Result

| | Before | After |
|---|---|---|
| FATURA train, 630 names: right / wrong / missed | 464 / 164 / 2 | 589 / 21 / 20 |
| Other fields changed on those 900 invoices | | 0 |
| 58 text PDFs (invoice2data, ZUGFeRD, unseen layout): fields changed | | 0 |
| 591 other development documents (bench-v0, bench-v1, scans, photos): fields changed | | 0 |

Still wrong or missed: a layout that prints the seller only at the foot of the page (30), and
logos glued to the name (9). These names were read by OCR and still go to review, so this saves
corrections; it does not raise the share accepted automatically.

The rules were written looking at these 30 train layouts, so the result on new layouts will be
lower: see the check on the 10 development layouts below.

## Check on development layouts

The 10 FATURA layouts of bench-real dev (none was looked at for these rules; 8 have a supplier name
in the gold, 5 invoices each): **25 of 40 right before, 25 of 40 after**. Three layouts still fail
every time. No other field and no decision changed on the 150 dev documents; two receipts without
a gold name got a different unreadable name.

So the gain is proven only on the layouts the rules were written from. They fix real patterns
(logo, buyer's column) and did no measured harm, but no general improvement may be claimed.

The text PDFs were checked last, and caught a mistake of the first version: "Bill to Address:"
became the supplier of an invoice that is accepted automatically. It is now read as a label.

## Verified by

`tests/unit/test_document_fields.py` (one test per pattern).
