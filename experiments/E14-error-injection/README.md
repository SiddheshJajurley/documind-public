# E14: if one value is read wrong, which rule notices?

**Question.** Every value on 60 correct documents is broken in turn, as if OCR had misread it
*with full confidence* (all views agreeing: risk R07 / IO-09, where agreement cannot help). Which
rule catches each error, and which errors are accepted silently? Design:
[docs/ERROR_INJECTION_DESIGN.md](../../docs/ERROR_INJECTION_DESIGN.md).

**Setup** (2026-10-26)
- **Base:** 40 invoices (seeds 6000-6039) and 20 receipts (6100-6119), text layer, all fields
  right and accepted (60 of 60).
- **Errors (1,920 cases):** OCR digit confusions (1-7, 3-8, 5-6, 0-8, 4-9, 2-7), adjacent digits
  swapped, a digit dropped, the decimal point lost, a value x10, subtotal and total or tax swapped,
  a **consistent change** (an item, its unit price, the subtotal and the total raised together so
  every sum holds), day and month swapped, a date one day off, one letter changed.
- **Scoring:** `caught_on_field` (the wrong field is flagged), `caught_elsewhere` (the document
  goes to review, another field is blamed), `unaffected` (the value still comes out right),
  `SILENT_WRONG` (accepted with a wrong value), `SILENT_MISSING` (accepted without a value the
  page prints).
- **Reproduce:** `python experiments/E14-error-injection/run.py [label]`. Reports:
  `output/report_before.json` (the rules before Stage 3.2), `output/report_after.json`.

## Results

| 1,920 cases | Before | **After Stage 3.2** |
|---|---|---|
| Caught (on the field / elsewhere) | 1,351 / 116 | **1,526 / 60** |
| Unaffected (still right) | 72 | 72 |
| **Silent: accepted without a printed value** | **82** | **0** |
| **Silent: accepted with a wrong value** | **299** | **262** |
| Clean documents with a false alarm | 0 of 60 | **0 of 60** |

**By field (after):**

| Field broken | Caught | Silent | Why silent |
|---|---|---|---|
| Total | 280 | 0 | |
| Subtotal | 279 | 0 (was 71) | |
| Tax | 265 | 3 | a 1-cent change inside R-TAX-001's rounding allowance |
| Item amount | 300 | 0 | |
| Two amounts swapped | 100 | 0 | |
| Consistent change (all sums hold) | 60 | 0 | caught by R-TAX-001 (the tax no longer fits the printed rate); the *tax* is blamed, not the changed fields |
| Amount paid | 100 | 0 (was 37) | |
| Due date | 96 | 0 (was 11) | |
| Date | 106 | **39** | receipts print no payment terms: no rule can check their date |
| Document number | 0 | **160** | no rule can check a number |
| Supplier name | 0 | **60** | no rule can check a name |

**Which rules caught errors (after):** R-ARITH-002 669, R-ARITH-001 608, R-TAX-001 553,
R-ARITH-003 184, R-PAY-001 180, R-DATE-003 171, R-REQ-001 79, R-DATE-002 40, R-DATE-001 24.

## What changed (the "complete rules" part of Stage 3.2)

1. **A printed label with an unreadable value is a review reason** (`value_unreadable`). Before,
   "Subtotal 15,89198" made the subtotal *missing*, and since the subtotal is not a required field
   the invoice was accepted without it (82 documents, subtotal or due date).
2. **A partial payment is reviewed** (R-PAY-001 fails as a warning when paid < total). Before, a
   misread digit in "amount paid" passed as a partial payment (37 documents).

Both keep all 60 clean documents accepted.

## What no rule can close (and what covers it)

- **Document number and supplier name (220 cases):** nothing on the page can confirm them.
  - Covered on OCR'd documents: every OCR'd document number goes to review (ADR-0026), and a
    supplier name needs every OCR view to agree (ADR-0024 settings).
  - Covered on text-layer PDFs: the text layer is checked against the page (ADR-0029, E26), so
    only a text layer that matches its own pixels is trusted.
  - Real closing needs supplier history (number formats, known names): Phase 4.
- **Receipt dates (39):** no payment terms to check against; the only check is "between 2000 and
  tomorrow".
- **Tax within one cent (3):** the rounding allowance R-TAX-001 needs because shops round tax
  differently.

## Limits

- Synthetic documents and synthetic errors, one error at a time; real OCR makes several at once
  (which the arithmetic catches more easily, not less).
- Errors were injected in the text-layer path with OCR-confidence policies off, to measure the
  rules alone; in production the OCR policies add their own reviews.
