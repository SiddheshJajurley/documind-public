# Re-reading item amounts on photos: design (Stage 2, third slice)

**Goal.** Since ADR-0025, unverified line items send a document to review. On the E19 photos,
11 documents are blocked **only** by their items, usually by one bad amount. Re-read the
amount cells from the image and verify more items, without verifying a wrong one.

## What goes wrong (measured on the E19 photo OCR)

Excluding the 650 px photos (retaken anyway), 116 of 1,071 true rows were not read right:

| Problem | Rows | Examples |
|---|---|---|
| Amount misread | 55 | decimal point dropped: "477" for 4.77, "1251" for 12.51; digit swapped: "8.06" for 8.86 |
| Row missing | 49 | almost all on 3 photos that are retaken or reviewed for other reasons |
| Amount unreadable | 12 | "S.2k", "$.87", "L533" |

In the 11 photos blocked only by items, most have a single bad amount.

## Spike: re-reading the amount cells (12 photos, 213 rows)

Each row's amount cell was cropped from the flattened image, enlarged to a 40 px text height,
and read in six ways:

| Mode | Right | Wrong | Bad rows fixed (of 15) |
|---|---|---|---|
| single line | 160 | 6 | 5 |
| single word | 50 | 13 | 1 |
| single line, sharpened | 179 | 7 | 6 |
| single line, digits only | 162 | 9 | 6 |
| single word, digits only | 85 | 30 | 1 |
| single line, sharpened, digits only | 179 | 10 | 6 |

Lessons:
1. **A re-read is not the truth.** Some misreads repeat in every mode ("5.37" for 5.57, four
   times). So a re-read may *propose* a value; it may not overwrite one.
2. **Word mode is poor on these crops,** and a digits-only list barely helps. Line modes are
   used.
3. **The fixable cases are mostly a lost decimal point:** "477" → "4.77", "3229" → "3.29",
   "1247" → "12:17" (a colon for the point).

## The design

### When it runs

Only on photos whose items are `unverified` and whose verdict is not `retake_photo`. Verified
documents are never re-read, so their result cannot get worse.

### 1. Crop the amount cells

- **Amount column:** the span of the readable rows' rightmost tokens, plus 0.6 text heights
  on each side.
- **Row band:** the row's line, plus 0.3 text heights above and below.

Every row is cropped, not only flagged ones: a digit swap ("8.06") carries no flag, only the
failed sum shows it.

### 2. Read each cell four ways and vote

The four ways: single line, single line sharpened, and both again with a digits-only list.
A colon or a semicolon between digits is read as a decimal point, since in an amount column
it can be nothing else. A reading counts only if it is a well-formed amount *with* a decimal
point.

A **vote** is a value read at least twice. A cell whose original reading has no decimal point
also counts the original as one vote for the same digits: "477" plus one "4.77" is two votes.

### 3. Primary and alternative per row

- **Primary:** the original amount if it is well-formed (it has a decimal point); otherwise
  the vote; otherwise none.
- **Alternative:** the vote, when it differs from the primary.

### 4. Choose, never overwrite

1. If every row has a primary and the primaries sum to the subtotal, use them. The sum check
   confirms them, as it does for any reading.
2. Otherwise, if the subtotal is **confirmed by another rule** (R-ARITH-002 or R-TAX-001),
   try switching at most **2** rows to their alternatives. Accept only if **exactly one**
   combination sums to the subtotal. A row with no primary must take its alternative.
3. Otherwise nothing changes, and the items stay `unverified`.

This is the resolver's arithmetic tie-break (ADR-0007), used on rows: it chooses between
readings that are both on the page. It never computes a missing value.

**Why limits?** Every extra combination is another chance to hit the subtotal by coincidence.
With at most 2 switches between vote-backed readings, a document has a handful of
combinations. A coincidental exact match to the cent needs a wrong combination to land on the
subtotal *and* the true one to be unreachable. Uniqueness rejects every case where both reach
it.

### 5. Evidence

- **Token:** a re-read value replaces that row's tokens inside the amount column with one
  token. Its box is the cell, its method is `reread` (or `reread_by_sum` when the sum chose
  it), and its agreement is votes / 4.
- **Row notes:** the item gets the note `amount_reread` or `amount_chosen_by_sum`. The original
  readings stay in the extraction's re-read report for the reviewer.
- **Re-run:** extraction runs again on the new tokens, so every rule and status is recomputed
  exactly as for any document.

## What it will not fix (said in advance)

- Amounts that no mode reads correctly: "8.86" was never read in the spike.
- Missing rows. A row that is not found at all is not re-read; that needs row detection from
  ink, a later step.
- Expected gain from the spike: about 4 of the 11 blocked photos. The measurement decides.

## How it is measured (E20)

All 64 E19 photos are run through the full pipeline with re-reading. Reported against E19
(items required):
- accepted documents, and verified items;
- documents accepted with a wrong header field (must stay 0);
- items verified but wrong (must stay 0);
- how many re-read values were used, and how many of those were wrong;
- the time re-reading adds per photo.

## Outcome (E20, implemented 2026-10-22)

Built as designed (`ocr/amount_reread.py`, `pipeline/reread_items.py`, run by
`extract_from_photo`).

| | Without | With re-reading |
|---|---|---|
| Photos accepted | 19/64 | 23/64 |
| Items verified | 29 | 33 |
| Re-read values used (wrong) | — | 4 (0) |
| Accepted with a wrong field / items verified but wrong | 0 / — | 0 / 0 |

All four repairs were lost decimal points. The arithmetic choice (`chosen_by_sum`) never fired.
Re-reading costs about 6 s per unverified photo. Full results:
[experiments/E20-item-reread/README.md](../experiments/E20-item-reread/README.md).

## Addendum: faint ink, Otsu reads, and numbers-only retakes (2026-10-22)

**Found on the review page:**
- **Photo rcp-photo-1100** (sharp, text 18 px) was told to retake the photo, with amounts read as
  letters: "Zoe" for 2.52, "aba it)" for 11.15, "Hels" for 7.13, and "1101" for 11.01.
- **The ink is faint and thin:** the 5th-percentile darkness is 185–216 on a 253 background,
  with a few dark specks. Tesseract's own thresholding loses such digits, and every grayscale
  re-read failed. Thresholding the crop first (Otsu, also after a light blur) read all of them
  correctly, at every scale.

**E21 ruled out adding Otsu views to every page.** Over 104 documents it read more (fields
wrong 21 → 16, rows right +21), but retake requests rose 25 → 37, and **one item list was
verified although wrong**.

That one case exposed a separate bug: a 1-cent tolerance on sums of printed amounts. "12.71"
read as "12.72" passed as 322.39 ≈ 322.38. Sums of printed amounts now must match exactly
(`validation.rules`); only the computed tax keeps a rounding allowance.

**What changed instead:**
1. **The amount-cell re-read** reads each cell 6 ways: the 4 before, plus Otsu and blur-then-Otsu.
2. **It also runs on a photo told to retake *only* because numbers were unreadable.** If the
   re-read verifies the items and the money fields are confirmed, the verdict becomes
   human_review (reason `numbers_unreadable_but_confirmed_by_reread`), never accept.
3. **A row amount with no decimal point** while other rows have cents is flagged
   `amount_no_decimal_point`.

**Measured, same OCR, before → after:**
- **64 photos (E20):** items verified 33 → 43; every row exact 35 → 44; re-read values used
  4 → 13, of which **0 wrong**; retake requests 17 → 15.
- **bench-v0 dev:** row recall 0.950 → 0.966; row precision 0.960 → 0.976; items verified
  46 → 48; retake requests 7 → 5.
- **Both:** still 0 accepted with a wrong field, and 0 items verified but wrong.
- **Cost:** re-reading takes about 7.8 s per photo that needs it (it was about 6 s).

**Photo 1100 on the review page:** "Needs review" instead of "Retake"; all 15 items right and
verified (olive oil 11.01).
