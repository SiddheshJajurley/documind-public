# ADR-0073: An underscore inside a word does not end it, and a money column's heading is not a label

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

DocuMind was run on public invoices it had never seen (ZUGFeRD corpus, invoice2data samples,
Northwind samples; local only, never committed). Two bugs appeared:

1. `invoice_number_1` was read as `1` and the document was **accepted**. PDFium's box of `_` lies
   below the letters, so the same-line test in `pdf/text_layer.py` ended the word there.
2. The column heading "Total Price" was read as the label "Total", with the first row's amount
   below it. That conflicted with the real total: 35 of 47 Northwind invoices lost their total.

## Decision

- One `_` between two letters or digits joins them, judged by the horizontal gap alone. A run of
  underscores, or one beside a space, is still a blank to fill in and still ends the word.
- A money label is dropped when its line is a table heading: no digit, no colon, and another
  column named on it (description, quantity or unit price). "Total Price" alone stays a label.
- `trust.VERSION` is "3", so a PDF uploaded again is read again instead of returning the old result.

## Consequences

Measured against `main` (4f9a67c):

| Check | Before | After |
|---|---|---|
| Northwind totals right (47 invoices) | 12 | 47 |
| Decisions changed, 1,725 cached documents | - | 0 |
| FATURA train: item tables that add up to the printed subtotal, of the 33 that changed | 0 | 29 |
| PDFs whose words changed, of 1,160 | - | 6, all underscore words |

- One FATURA document no longer has a tax of 0.00: it was a row's value from the TAX column.
- A summary printed as one table row under "Quantity / Tax / Total" headings now loses those
  values and goes to review. No measured document has this layout.
- No threshold or confidence model changed.
