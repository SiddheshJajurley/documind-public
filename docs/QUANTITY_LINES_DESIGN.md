# Quantity lines on photos: repair by layout and arithmetic

**Problem** (found on the review page, photo rcp-photo-1100): under an item, receipts print a
quantity line, "2 x 20.50". Two things went wrong:
1. **Lost:** OCR read it as "2 x.20:.50". The quantity-line rule needs a clean price after the
   "x", so the line was dropped. The item lost its quantity and unit price.
2. **Phantom:** "3 x 24.73" was read as "Box 24073" (the "3 x" as letters, the decimal point as
   a "0"). It then counted as a separate item, with amount 24,073.

**How often** (56 E19 photos, the 650 px ones excluded): of 378 quantity lines, **273** were
attached correctly, **61** were lost, **10** were attached with wrong values, and 34 belonged
to items whose row was missing anyway. Separately, **63** extracted rows had an amount that is
not a true item amount; phantoms are among them.

**Read correctly, these lines are often still there.** The lost line was read, just garbled
(both views: "2 x.20:.50", "23%.20..50"). A spike re-reading the crops gave "2x 20.50" and
"3.24.73": better, but still not clean. So the fix must work on imperfect text.

## Two facts make a safe repair possible

1. **Layout.** An item row's amount ends at the right edge of the amount column. A quantity line
   is indented and its numbers end far left of that edge: "24073" ends at x = 244, while the
   amounts end near x = 620.
2. **Arithmetic.** The item above has its own amount, read independently: quantity × unit price
   must equal it to the cent. 2 × 20.50 = 41.00 and 3 × 24.73 = 74.19 confirm the readings.
   Garbage almost never multiplies out exactly.

## The design (in `extraction.line_items`; text only, so every path benefits)

1. **Sub-lines are never items.** In plain mode, a line between items whose last number ends
   more than `AMOUNT_EDGE` text heights left of the amount column's edge is a *sub-line* of the
   item above. It is not an item row, so the phantom row disappears. Its words become that
   item's `quantity_line` evidence, so the review page shows them.
   - The amount column's edge is the median right edge of the rows' amounts. It needs at least
     3 such rows, otherwise this rule is not applied.
2. **Lenient reading, strict confirmation.** For a quantity-shaped or sub-line, list the
   candidate (quantity, unit price) readings:
   - **quantity:** the leading whole number (1–99), or, when it is unreadable ("Box"), the whole
     number amount ÷ unit price;
   - **unit price:** the digits after it with the last two as cents ("x.20:.50" → 20.50), and the
     same digits with one "0" removed where a decimal point may have been read as "0"
     ("24073" → 24.73).

   A candidate is used **only if** quantity × unit price = the item's amount (±0.01), and
   **only if exactly one** candidate fits. Otherwise nothing is attached, and the line stays
   evidence with the note `quantity_line_unreadable`.
3. **Marked, never hidden.** A repaired line adds `quantity_line_repaired` to the item's notes.
   A quantity computed rather than read keeps `quantity_inferred`. The amount, the money that
   counts, is never changed: only quantity and unit price are filled.
4. **R-ARITH-003** (quantity × price = amount) does not re-check a repaired line: it was only
   accepted because it passes, so checking it again proves nothing (the same as for inferred
   quantities).

## Why it is safe

- **Money is untouched.** Sums and totals use the item amounts, which this never changes. The
  only total effect is removing phantom rows, which were not items at all.
- **Coincidences are rejected.** A wrong reading must multiply *exactly* to the item's amount,
  and be the *only* candidate that does.
- **What happens when it cannot be confirmed:** the line stays as evidence with a note,
  exactly as unsure as before, never guessed.

## What it does not do

- **Re-reading the line from the image** (the spike's approach): only if the measurement shows
  many lines that layout and arithmetic cannot repair.
- **Rows whose item is missing entirely** (34): there is no amount to confirm against.

## How it is measured

- **On the 56 photos:** quantity lines attached right, lost and wrong; extra rows; documents
  with every row exact; items verified; and the safety numbers (items verified but wrong,
  documents accepted with a wrong field).
- **Then the bench-v0 dev baseline,** to show nothing else moved.

## Outcome (built 2026-10-22)

Built as designed in `extraction/line_items.py`, plus two cases found while measuring:
- **A misread "x".** A line of numbers with no words under an item ("3) 12.38", "3 = 10.65")
  is also a quantity line. It goes through the same lenient reading and strict arithmetic.
- **A unit price without its decimal point** ("2 x 39" for 3.91) was taken as read before.
  It now goes through the repair too, which gets 3.91 from 2 × 3.91 = 7.82.
- **A label with a stray mark** ("\ufffdSUBTOTAL") was missed, and the subtotal line became an
  item. Labels now ignore symbols at either end (`labels._label_word`; currency signs are not
  affected).

**56 photos** (E19 cache, 650 px excluded), quantity lines:

| | Before | After |
|---|---|---|
| Attached right | 273 | **301** |
| Attached with wrong values | 10 | **1** |
| Lost | 61 | 42 |
| Extra rows with a wrong amount | 63 | 57 |
| Repaired lines that are wrong | — | **0 of 28** |
| Items verified but wrong | 0 | **0** |

**E19, all 64 photos:** documents with every row exact went 31 → 33, items verified 29 → 32.
Invoices are unchanged (they print no quantity lines).

**bench-v0 dev:**
- micro F1 0.955 → 0.957;
- documents with every row exact 46 → 47; items verified 44 → 46;
- subtotal F1 0.914 → 0.923 and date F1 0.974 → 0.983, from the label fix;
- still 0 accepted with a wrong field, and 0 items verified but wrong.

**Checked on the review page** (photo rcp-photo-1100, re-processed):
- "2 x 20.50", "2 x 23.49" and "3 x 24.73" are boxed as parts of their items;
- the "Box 24073" phantom is gone;
- "Dish soap" shows 3* × 24.73 = 74.19 with the repair explained.

**Still open:** 42 quantity lines are lost, mostly blur misreads that no reading multiplies
out ("3 = 22.38" for 12.38). Re-reading those lines from the image is the next lever. The
remaining extra rows are misread amounts ("1251" for 12.51), which the photo re-read step
handles when it can.
