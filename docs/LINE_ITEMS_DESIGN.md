# Line items: design (Stage 2, second slice)

**Problem.** In E18 the most common reason for a review was `subtotal:failed:R-ARITH-001`: the
line items did not add up to the subtotal. The five header fields were usually right. Baseline
measured with E19 (60 invoices from E15's cached OCR, scored against the generators' true
items):

| | Baseline |
|---|---|
| Rows found (recall) | 0.670 |
| Rows found that are real (precision) | 0.953 |
| Invoices with every row exactly right | 31/60 |
| R-ARITH-001 pass / fail / not evaluable | 31 / 27 / 2 |

## What goes wrong (from reading the failures, not guessed)

1. **Whole rows disappear, even on clean pages. This is the biggest cause.** Quantities are
   single digits, which OCR reads badly. On clean invoice 102, one garbage "quantity" token was
   seven rows tall (`&N`, y = 583–744). Lines are built by vertical overlap with the line's
   *growing* box, so that token glued three item rows into one "line". That line had three
   amounts in its Amount column, so it was not an item, and three rows were lost.
2. **Digits dropped from an amount:** "25.30" for 525.30, "317.60" for 5,317.60. Nothing
   noticed it at row level.
3. **Unreadable quantities** (`�`, `wo`, `&N`): the quantity is None on most rows, so the row
   check R-ARITH-003 (quantity × unit price = amount) could not run.
4. **Blame goes to the wrong field.** A failed item sum marked the *subtotal* for review, even
   when the subtotal was already confirmed by total = subtotal + tax and by the tax rate. A
   missing row says nothing about whether the printed subtotal is right.

## The design

### 1. Robust line grouping (fixes cause 1)

- A line's vertical band is the **median** top and bottom of its tokens, not their union. One
  odd token can no longer stretch it.
- A token more than twice the page's median token height is **tall**: probably a misread
  smudge, a vertical rule or merged characters. A tall token joins the one line it overlaps
  most and never starts or widens a line.

This is shared geometry, so the header fields benefit too. The rule only changes anything when
a token is abnormally tall.

### 2. Rows that cannot be read are kept, not dropped

A line *between two item rows* that has a description (a word of three or more letters) and
something printed at the amounts' right edge, but no single readable amount, becomes a row with
`amount = None` and the note `amount_unreadable`. Short fragments, and lines before the first or
after the last item, are not rows. (Both refinements came from E19: shadow fragments such as
"as" were blocking correct receipts.) The
sum check then knows the item list is **incomplete**, instead of silently summing fewer rows.
A reviewer sees exactly which row to fix.

### 3. Row-level checks (fixes causes 2 and 3)

For every row with an amount and a unit price:
- quantity read: R-ARITH-003, quantity × unit price = amount (as before);
- quantity unreadable: the **implied quantity**, amount ÷ unit price. If it is a whole number
  from 1 to 999, the row is consistent and the quantity is recorded as *inferred* (never as
  read). If not, the row gets the note `amount_not_multiple_of_unit_price`. A dropped digit
  ("25.30" against a unit price of 105.06) shows up here.

Row checks report; they never change a value. "Inferred" means computed, and stays visible as
such in the output.

### 4. One status for the line-item block

| Status | When |
|---|---|
| `verified` | every row has an amount, and the amounts sum to the subtotal (R-ARITH-001 passes) |
| `unverified` | rows were found, but some row is unreadable or the sum fails |
| `absent` | no item rows found |

`verified` is the only status that claims the items are right. E19 counts **verified but
wrong**, and it must stay 0.

### 5. Blame the right thing (fixes cause 4)

- If R-ARITH-001 fails and the subtotal is **confirmed by another rule** (R-ARITH-002 or
  R-TAX-001 passed), the failure is attributed to the line items (`line_items:failed:R-ARITH-001`).
  The subtotal is not flagged.
- If the subtotal has no other confirmation, it is flagged as before.

### 6. Unverified items block acceptance (decided: ADR-0025)

`ExtractionSettings.line_items_required`:
- **True (the default, your decision of 2026-10-22):** unverified items send the document to
  review, with the reason `line_items_unverified`. An accepted document has confirmed header
  fields *and* verified items. `absent` items (a receipt that prints only a total) do not
  block.
- **False (per deployment, for expense totals):** the document can be accepted on its header
  fields, and its items are reported as `unverified`, never claimed right.

## What is deliberately not done

- **No arithmetic repair.** When one row "obviously" explains the gap, the system still does
  not rewrite it. Showing it as a suggestion to the reviewer is a possible later step.
- **No learned table model.** Rule-based rows are enough for these layouts. Real receipts,
  with wrapped descriptions, discounts and multi-line items, are a later stage.

## How it is measured

E19 re-runs the 60 invoices and the 64 receipt photos with the true items. It reports row
recall and precision, exact documents, R-ARITH-001 outcomes, decisions, the E18 safety metric
(accepted with a wrong header field), and **items verified but wrong**. Both safety numbers
must stay 0.

## Outcome (E19, implemented 2026-10-22)

Built as designed, with three refinements found while measuring:
- in column mode, the description is the run of closely spaced words that starts the line
  ("pack of 12" was going to the Qty column);
- a line that starts like "2 x 6.88" is never an item row, even when garbled;
- the unreadable-row rule above (3-letter word, something at the amounts' edge).

| | Before | After |
|---|---|---|
| Invoice row recall | 0.670 | 0.967 |
| Invoices with every row exact | 31/60 | 53/60 |
| Accepted (invoices + photos), items required (default) | 48/124 | 64/124 |
| Accepted, items optional (`line_items_required=False`) | 48/124 | 84/124 |
| Accepted with a wrong header field | 0 | 0 |
| Items verified but wrong | — | 0 |

Full results and limits: [experiments/E19-line-items/README.md](../experiments/E19-line-items/README.md).
