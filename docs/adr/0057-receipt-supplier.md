# ADR-0057: A receipt's shop name is the first name-like line above its contact lines

- **Status:** Accepted (your decision 3, 2026-11-03, see ADR-0054)
- **Date:** 2026-11-04

## Context

On the bench-wild dev phone receipts the supplier was right on 22 of 100. The invoice rule from
fix 4 (ADR-0051) often picks the city line under the shop name ("City, ST 12345"), or the
tallest line, which on a receipt is often a stylised logo OCR misreads. On a receipt, the shop's
name heads the slip, above its address and phone number.

## Decision

`document_fields.find_supplier` takes the routed kind. On a page routed `receipt` with no
"Supplier:" label, the supplier is the first line above the first **contact line** with at least
3 letters (MIN_NAME_LETTERS) that is neither a title nor a "Key: value" line.
- **Contact line:** a contact key learned from FATURA train (ADR-0051), an email or web
  address, a street number followed by a word, or a phone number (7 or more digits, with few
  letters).
- The name is the line's leading run of closely spaced words (resolution `receipt_header`).
- Invoices keep fix 4's rule. A name is never confirmed, so it always goes to review on OCR doubt.

## Consequences

Measured on the cached OCR, old code against new:
- **bench-wild dev:** supplier 22 → **27 of 100** right, so 7 gained and 2 lost (a line of OCR
  noise read as letters; a name cut at a wide gap). With dates and routing: micro F1 0.488 →
  **0.583**, 0 accepted wrong.
- **bench-real dev:** no change. CORD has no supplier gold, and FATURA invoices keep their rule.
- **What is left:**
  - logos OCR cannot read;
  - names whose gold spans two lines ("shop name / branch");
  - names misread by a letter.

  A model that reads the logo, plugged in through Part A (ADR-0052), is the way to a large gain.

## Reconsider when

- More receipts with supplier gold that may be learned from: learn how many lines a shop's name
  spans.
