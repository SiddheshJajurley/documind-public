# ADR-0055: Receipts routed by their narrow text, threshold learned

- **Status:** Accepted (your decision, 2026-11-03, see ADR-0054)
- **Date:** 2026-11-04

## Context

Routing scores typed phrases: "receipt", "thank you", "cashier"... 76 of 100 bench-wild dev phone
receipts, and all 100 CORD receipts on bench-real dev, were routed `unknown`, so the receipt
rules never ran. 40 of the phone receipts carry none of the phrases. Your rule is that new
evidence is learned from data, not typed.

## Decision

- **Receipts are narrow.** The text block's width, in median character widths, is about 30–48 on
  a receipt and 70–100 on an A4 invoice (`doctype.text_width_chars`: from the 2nd percentile of
  left word edges to the 98th of right edges, over words of 2 or more characters).
- **Learned threshold** (`scripts/build_routing.py` writes `src/documind/lexicon/routing.json`).
  - It is learned from CORD **train** receipts (800) and FATURA **train** invoices (150): the
    width that misroutes the smallest share of each, weighted equally.
  - Result: **54 characters**. 0.25% of training receipts are wider, and 8.7% of training
    invoices are narrower.
- **Where it applies.** In `classify`, a page that would be `unknown` and has **no invoice
  evidence** (0 invoice points) becomes a receipt when its text is at most 54 characters wide
  (signal `narrow_text`). A page with any invoice wording is decided as before.

## Consequences

Measured on the cached OCR, old code against new:
- **bench-wild dev:** routed `receipt` 17 → **84 of 100**; field values unchanged.
- **bench-real dev:**
  - CORD receipts routed `receipt` 0 → **80 of 100**;
  - all 39 routed FATURA invoices are still invoices, and no invoice became a receipt;
  - no field changed, and 0 accepted wrong.
- **Synthetic text-layer snapshot (150):** unchanged.

## Reconsider when

- Narrow invoices (a till-printed invoice) with no invoice wording appear: they would be routed
  as receipts. Their checks are the receipt's, and nothing is accepted on routing alone.
