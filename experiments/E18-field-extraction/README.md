# E18: field extraction on real OCR output

**Question.** Are total, subtotal, tax, date and document number extracted correctly from OCR
of damaged documents? Above all: is any document **accepted** with a wrong field?

**Setup** (2026-10-21)
- **Part 1:** the 60 degraded invoices of E15 (10 invoices × 6 damage types), from E15's
  cached OCR, as consensus over its 7 views.
- **Part 2:** 8 E16 receipt-photo scenarios × 8 photos, through the full photo pipeline plus
  extraction.
- **Settings:** date order DMY (configured); the page's own dates take precedence.
- **Scoring:** a field is **right** (equals the truth), **abstained** (missing or conflict, so
  no value claimed) or **wrong** (a value claimed that differs).
- **Reproduce:** `python experiments/E18-field-extraction/run.py` (about 3 minutes).

## Part 1: invoices (60 documents, 300 fields)

After the two fixes below:

| Damage | Total right | Fields wrong | Accepted | **Accepted with a wrong field** |
|---|---|---|---|---|
| clean | 10/10 | 0 | 8/10 | **0** |
| blur 1.2 | 10/10 | 0 | 6/10 | **0** |
| blur 2.0 | 10/10 | 2 (subtotal, tax: decimals dropped) | 3/10 | **0** |
| 100 DPI | 10/10 | 0 | 5/10 | **0** |
| noise + JPEG | 9/10 (1 abstained) | 0 | 4/10 | **0** |
| phone-like | 10/10 | 1 (subtotal "41395.71" for "11395.71") | 3/10 | **0** |

The total was never wrong. Every wrong field was caught, either by a failing arithmetic check
or by the `amount_format_uncertain` flag.

**Two bugs found by reading the errors, fixed, with regression tests:**
- A value was taken from the line *below* that belonged to another field: OCR had dropped the
  subtotal's number, and the VAT amount underneath was taken instead.
- A misread rate ("23%" read as "234") was taken as the tax.

Before the fixes there were 5 wrong fields; after, 3. Silent errors were 0 in both runs.

## Part 2: receipt photos (64 photos)

| Scenario | Total right | Fields wrong | Decisions | Page-level verdict alone | **Accepted with a wrong field** |
|---|---|---|---|---|---|
| A clear | 8/8 | 0 | accept 5, review 3 | accept 3 | **0** |
| B far, 900 px | 7/8 | 1 (tax "7475" for "74.75", flagged) | accept 2, review 6 | accept 1 | **0** |
| B far, 650 px | 8/8 | 4 | review 2, retake 6 | — | **0** |
| C blurry | 7/8 | 2 | accept 2, review 4, retake 2 | accept 3 | **0** |
| C faded + shadow | 8/8 | 0 | accept 1, review 1, retake 6 | — | **0** |
| C folded | 8/8 | 0 | accept 4, review 1, retake 3 | accept 1 | **0** |
| D upside down | 8/8 | 0 | accept 5, review 3 | accept 3 | **0** |
| E two receipts | 8/8 | 0 | review 8 | — | **0** |

## What we learned

1. **0 silent errors on 124 documents.** Nothing was accepted with a wrong field. 48 documents
   were accepted (29 invoices, 19 photos), so the 95% upper bound on the silent-error rate per
   accepted document (rule of three) is still about 3/48 = 6%.
   More, and real, data is needed to claim better.
2. **Arithmetic turns doubt into confidence.** Field-level checking accepted 19 photos where
   the page-level verdict accepted 11, and all 19 were correct. "Some number was uncertain" no
   longer sends a photo to review when the totals are confirmed by the page's own arithmetic.
3. **The total is the most reliable field** (never wrong in 124 documents). Most remaining
   errors are subtotal or tax with a dropped decimal part, which the flags catch.
4. **Line items are the weak point.** The most common review reason is `R-ARITH-001` (items
   don't add up to the subtotal) when the five fields are right. Line-item reading is cruder
   than field reading, especially with OCR'd quantities. This costs reviews, not correctness,
   and is the next thing to improve.
5. **Distance still decides** (650 px: 6/8 retake), consistent with E16.

## Caveats

- Synthetic documents, one engine, 8–10 documents per condition.
- The labels were written knowing the generators' wording. The hand-built tests use other
  wording, but real receipts will need more labels.
- The date order is configured as DMY. Without it, ambiguous dates are conflicts, by design.
