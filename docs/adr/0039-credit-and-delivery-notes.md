# ADR-0039: Credit notes and delivery notes are document types of their own

- **Status:** Accepted (your decision, 2026-10-27: "continue with 6.2 (credit notes and delivery
  notes as real document types) as designed")
- **Date:** 2026-10-27

## Context

Since Stage 3.5 (ADR-0031) credit notes and delivery notes were routed `other` and always reviewed.
They are common, and each has what an invoice lacks: a credit note refers to the invoice it
credits; a delivery note lists goods and quantities, usually with no amounts at all.

## Decision

1. **Routing by title only.** "CREDIT NOTE", "TAX CREDIT NOTE", "CREDIT MEMO" and "DELIVERY NOTE",
   "DISPATCH NOTE", "DELIVERY DOCKET" in the header decide the type, before any other title. Their
   wording is too close to an invoice's to score. Debit notes, quotations, purchase orders,
   statements and pro forma invoices stay `other`.
2. **Fields.** Every type keeps the nine common fields, so the rules, the review page and exports
   read every result the same way. Plus:
   - credit note: `original_invoice_number` (required with total, date and number);
   - delivery note: `order_reference`, `delivery_address`, `total_quantity`; only date and number
     are required (no amounts).
3. **Labels per type.** A label belongs to the types that have its field: "Total qty", "Order no",
   "Delivery no", "Original invoice" are read only on their type. On an invoice they claim nothing,
   exactly as before (146 invoice, receipt and look-alike outputs compared before and after:
   identical).
4. **Credit amounts.** "-1,234.56", "(1,234.56)" are read as positive credits with the note
   `printed_negative`, so the invoice arithmetic applies unchanged. "1,234.56 CR" also reads as
   1,234.56 (the "CR" is a separate word, not recorded).
5. **Rules.** R-CRN-001: the original invoice number looks like an invoice number and is not the
   credit note's own. R-QTY-001: every delivered quantity is a positive whole number. R-QTY-002:
   they add up to the printed total quantity (a confirming rule, like the invoice arithmetic).
6. **Delivery note items** (`find_quantity_items`): a table with a description and a quantity
   column ("Code" and "Unit" columns recognized); amounts not needed. Verified only when R-QTY-001
   and R-QTY-002 pass; **without a printed total quantity the items cannot be checked, and the
   note goes to review**. No items at all: review (`line_items_absent`).
7. **Schemas** `credit_note/1.0.0` and `delivery_note/1.0.0`. An accepted delivery note must
   list at least one item, each with a quantity. The other schemas are unchanged (byte for byte).
8. Order references and original invoice numbers read by OCR go to review, like document numbers
   (ADR-0026). The text-layer check also cross-checks the new fields' words.

## Consequences

- **E31** (114 files, 126 documents): 126/126 routed right, 773 fields right, 0 wrong, 1 missed,
  **0 accepted with a wrong field or quantity**. Text credit notes: 40/40 accepted in all four
  ways of printing a credit. Text delivery notes: 27/27 with a total quantity accepted; 13/13
  without go to review. Bare look-alikes (an invoice retitled) all reviewed. Batches of invoice +
  credit note + delivery note split 6/6. Scans: all reviewed (OCR'd numbers), with 1 misread
  quantity caught by R-QTY-002.
- Live: a credit note printed with minus signs and a delivery note were both accepted on the
  running stack; the review page shows the new fields and checks.
- **Limits:** generated documents only; one quantity column (no "ordered" vs "delivered"
  columns); delivery address read as a block under its label, nothing more structured; a
  credit note with mixed signs fails its arithmetic and is reviewed, not corrected.
