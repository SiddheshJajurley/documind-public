# ADR-0025: Unverified line items send the document to review

- **Status:** Accepted (your decision, 2026-10-22)
- **Date:** 2026-10-22

## Context

Line items now carry one status ([LINE_ITEMS_DESIGN.md](../LINE_ITEMS_DESIGN.md)):
- `verified`: every row has an amount, the rows sum to the subtotal, and no row check failed;
- `unverified`: rows were found, but one is unreadable or the sum fails;
- `absent`: no rows found.

A failed item sum is blamed on the items, not on a subtotal that other rules confirm. That
leaves a policy question: may a document whose header fields are confirmed be accepted while
its items are `unverified`?

## Alternatives

| Option | Accepted in E19 (124 documents) | What an accepted document guarantees |
|---|---|---|
| **A. Items required** (`line_items_required=True`) | 64 (45 invoices, 19 photos) | Header fields confirmed **and** items verified |
| B. Items optional (`False`) | 84 (54 invoices, 30 photos) | Header fields confirmed; items may be `unverified` (labelled, never claimed right) |

Before the line-item work, 48 were accepted. Both options had 0 documents accepted with a wrong
header field and 0 items verified but wrong.

## Decision

**Option A, `line_items_required=True` by default.** The items may feed accounting, so an
accepted document must have items that add up. Unverified items add the review reason
`line_items_unverified`.

- **`absent` items do not block acceptance.** A receipt that prints only a total has none.
  The decision covers *unverified* items; this case is recorded here to be confirmed.
- **The setting stays per deployment.** An expense-totals deployment can set it to False and
  get option B's behaviour.

## Consequences

- E19 with the default: 64 of 124 accepted, against 48 before the line-item work. All the gain
  is on invoices (29 → 45), where grouping and joining fixes made the items verifiable. Photos
  stay at 19 accepted: receipt rows are lost in OCR (row recall 0.872), so their items rarely
  verify.
- `line_items_unverified` is now the top review reason (14 invoices, 20 photos). To lower it,
  improve OCR on the item rows (re-reading the amount column), not the acceptance rule.
- Revisit if real documents show that most item failures are on documents nobody needs items
  for.
