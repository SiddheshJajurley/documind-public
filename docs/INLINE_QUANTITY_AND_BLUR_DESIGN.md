# Quantities on the item line, and what blur does: design (proposed, 2026-10-22)

Two concerns you raised:
1. When the quantity is printed on the same line as the item ("Bananas 2 x 1.20 2.40"), it is
   sometimes caught and sometimes missed, and the misses affect the result.
2. Blurry photos confuse the reading.

Both were checked before designing anything.

## 1. Quantities on the item line

**Tested on hand-built rows (current code):**

| Row | Result |
|---|---|
| `Bananas 2 x 1.20 … 2.40` | Description "Bananas 2 x 1.20"; quantity and unit price **never read** |
| `Bananas 2x1.20 … 2.40`, `Bananas 2 @ 1.20 … 2.40` | Same |
| `2 x Bananas … 2.40` | **The item disappears.** The row starts like a quantity line, so it is taken as one |
| `Bananas x2 … 2.40` | "x2" stays in the description. Correct as it is: it may be a pack size ("Eggs x12") |

**Why:** the rules only know a quantity printed on its own line under the item (the synthetic
receipts' layout).

### Design

1. **A row with a word is an item, whatever it starts with.** A line counts as a quantity line
   only if it has no word of two or more letters. "2 x Bananas 2.40" is an item.
2. **Look for a quantity inside the item row.** In the row's words before the amount, find a
   quantity pattern:
   - `q x u`, `q×u`, `qxu`, `q @ u`, `q * u`, anywhere in the row;
   - a leading `q x` / `q` before the description;
   - the same lenient reading of garbled text as for quantity lines.
3. **Accept it only if the arithmetic confirms it:** quantity × unit price = the row's own
   amount, exactly, and exactly one reading fits.
   - **When confirmed:** those words get the roles `quantity` and `unit_price` (boxed separately
     on the review page) and leave the description: "Bananas 2 x 1.20" becomes "Bananas" with
     2 × 1.20 = 2.40.
   - **When not confirmed:** nothing changes, and the text stays in the description. A pack size
     such as "Eggs x12" or "6x" therefore never becomes a quantity by mistake: 12 × anything is
     not this row's amount.
4. **Measured on a second synthetic receipt layout** that prints quantities inline, with the
   same photo scenarios. Today's layout must not get worse.

## 2. Blur

**Measured** (the 8 blurry E19 photos, σ = 2.0, current code):
- **Photos:** 3 read completely right, 4 were told to retake (1 gave nothing usable), 3 wrong
  field values in all (**none accepted**).
- **Item amounts:** 90 right, **22 decimal point lost**, 10 garbled, 7 unreadable, **5 one digit
  swapped** (8→0, 5→3, 1→2, 1→4, 1→7).

**What already protects us:**
- **Lost decimal point** (the biggest group): flagged `amount_no_decimal_point`; the amount
  re-read restores many.
- **Swapped digit** (the dangerous one, it looks valid): the sums must now match exactly, so a
  swap breaks them and the items stay unverified.
- **Garbled or unreadable:** the row is suspect or missing, so the document is not verified.

### Design

1. **Do not auto-correct swapped digits.** Choosing "the digit that makes the sum work" among
   blur confusions (8/3/0, 5/6, 1/7) is how a wrong value gets confirmed. They stay flagged
   for a person.
2. **Decide earlier which photos are too blurry** (experiment E22): a blur sweep (σ 1.0 to 3.0)
   on the same receipts, to find the sharpness where reading collapses (photo 304 gave nothing
   usable) and set the retake threshold there. The person then gets "retake the photo" at once,
   instead of a page of garbage to review.
3. **Re-read blurry photos with deblurred crops:** the amount re-read gets one more read on a
   sharpened, enlarged crop. It counts only if the exact-sum check passes, as now.

## What stays the same

- Money is never changed by a repair.
- Every repair is noted and visible on the review page.
- Nothing becomes `verified` unless the sums match exactly.
