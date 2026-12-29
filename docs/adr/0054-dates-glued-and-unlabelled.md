# ADR-0054: Dates with a glued label, and the one date on a page

- **Status:** Accepted (your decision, 2026-11-03: "Yes: build the phone-photo fixes with all
  three recommendations, in the order dates, routing, cut-off, supplier.")
- **Date:** 2026-11-04

## Context

On the bench-wild dev phone receipts, 37 of the 43 gold dates were missed with nothing predicted
(ADR-0053). Two causes, measured on the cached OCR
([PHONE_PHOTO_FIXES_DESIGN.md](../PHONE_PHOTO_FIXES_DESIGN.md), part 3):
- **Glued labels.** OCR joins the label and the date into one word, and the parser saw no date.
- **No label at all.** Receipts print the date alone, next to the time. On 35 of the 43, the
  page shows exactly one distinct date.

## Decision

1. **Glued labels** (`normalize/dates.py`). When a word is not a date, the part after its last
   ":" is tried, without leading punctuation. A time ("10:57") is still not a date.
2. **The one date on a page** (`extract._single_date_on_page`). When no labelled date is found,
   every span of up to 3 words on a line is parsed. If the page shows exactly one distinct date,
   it is the document's date (resolution `single_date_on_page`, note `date_unlabelled`).
   - Two or more dates leave it missing, for example a purchase date and a "return by" date.
   - One whose day/month order is unknown leaves it missing.
   - A date is never confirmed by arithmetic, so its OCR agreement and the calibrated confidence
     decide review, as for any date (your decision 2). The future-date rule rejects an OCR
     misreading such as "9881-1-1".
3. **Gold fix** (`scripts/make_bench_wild.py`). WildReceipt's year-first dates (2016-01-22) were
   read as day-month-year, so the gold was wrong on 3 dev receipts. The fixed builder rewrote the
   dev and test gold. The test split has never been run, and its manifest (image hashes and
   paths) is byte-identical.

## Consequences

Measured by re-extracting the cached OCR words, old code against new:
- **bench-wild dev:** date 6 → **38 of 43** right, 0 wrong; micro F1 0.488 → 0.566.
- **bench-real dev:** no field changed. FATURA dates are labelled, and CORD has no date gold.
- **Synthetic text-layer snapshot (150):** unchanged.

## Reconsider when

- A receipt prints two dates and the wanted one is missed: learn which one is meant, for example
  the date next to a time, from training receipts with date gold.
