# E20: re-reading item amounts on photos

**Question.** Since ADR-0025, unverified line items send a document to review, and on photos
they block 11 documents on their own. Can re-reading the amount column from the image verify
more items without verifying a wrong one?

**Setup** (2026-10-22)
- **Photos:** the 64 receipt photos of E18 and E19 (8 scenarios × 8), with default settings
  (items required).
- **Exact comparison:** each photo is read once, and its extraction is scored *without* and
  *with* re-reading on the same OCR.
- **Reproduce:** `python experiments/E20-item-reread/run.py` (about 4 minutes, Tesseract in
  Docker, CPU only).
- **Design:** [docs/ITEM_REREAD_DESIGN.md](../../docs/ITEM_REREAD_DESIGN.md), including the
  spike that chose the read modes.

## Results

| | Without re-reading | With re-reading |
|---|---|---|
| **Accepted** | 19/64 | **23/64** |
| Items verified | 29 | **33** |
| Photos with every item row exact | 31 | 35 |
| Row recall | 0.872 | 0.875 |
| **Accepted with a wrong header field** | 0 | **0** |
| **Items verified but wrong** | — | **0** |
| Re-read values used / of them wrong | — | 4 / **0** |

| Scenario | Accepted before → after | Re-read values used |
|---|---|---|
| A clear | 5 → 5 | 0 |
| B far, 900 px | 2 → 3 | "4.77" (read "477") |
| B far, 650 px | 0 → 0 | 0 |
| C blurry | 2 → 3 | "4.77" (read "477") |
| C faded + shadow | 1 → 1 | not needed |
| C folded | 4 → 4 | 0 |
| D upside down | 5 → 7 | "3.29" (read "3229"), "12.17" (read "1247") |
| E two receipts | 0 → 0 | 0 |

**Re-read outcomes:**
- 44 photos were never re-read: their items were verified, or the photo got a retake request.
- 4 photos: `primaries_sum`. The voted readings added up, and all 4 were fixed.
- 13 photos: `no_fit`. No reading set added up, so nothing changed.
- 2 photos: `rejected_by_checks`. The new extraction still did not verify, so the original
  was kept.
- 1 photo: `subtotal_unconfirmed`.

## What we learned

1. **It works on the case it was designed for:** a lost decimal point. All four repairs were
   that case ("477" → 4.77, "1247" → 12.17), and the spike predicted about four.
2. **The safety rule held.** Four values were used and all four were right. Nothing was
   accepted wrong.
3. **The arithmetic choice never fired** (`chosen_by_sum`: 0). When a re-read disagreed with a
   well-formed original, the sum never had exactly one fit. So the extra power was not needed
   here; it is unit-tested, but its real-world value is unproven.
4. **Most blocked photos stay blocked (13 `no_fit`).** Typical causes: an amount no mode reads
   correctly ("8.86"), several bad rows on one photo, or a row missing entirely. Re-reading
   cells cannot fix a row that was never found.
5. **Cost: about 6 s per re-read photo** (4 OCR batches over every row), and only for
   unverified photos (20 of 64 here). That is acceptable for a background worker, and slow
   for an interactive check.

## Limits and next steps

- Synthetic receipts, one engine, 64 photos. Four repairs are a small sample.
- **Faster:** read the flagged rows first, and every row only when that does not help. Or use
  two modes instead of four, since `line_sharp` and `line_sharp_digits` did most of the work in
  the spike.
- **Missing rows:** find item lines from ink in the amount column (as E17 finds unread ink),
  then read them as new rows. That is where the remaining photo recall is lost.
- Everything here runs on CPU, as the hardware rule requires (ADR-0022).
