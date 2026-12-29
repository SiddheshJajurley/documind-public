# E17: unread-ink recovery for dropped single-digit quantities

**Question.** E15 showed that one full-page Tesseract pass drops or misreads isolated short
tokens (a "4" alone in a quantity column). Does reading each piece of unread ink on its own
fix that, without inventing values?

**Algorithm** (`documind.ocr.recovery`):
1. Find ink that no consensus word covers.
2. Crop each piece with a margin and enlarge it to about 40 px tall.
3. Read it three ways: single-word mode, single-line mode, and single-word mode on a
   sharpened copy.
4. Accept a reading only when at least 2 of the 3 agree.

**Setup.** The same 10 clean invoices as E15 (seeds 100–109, 200 DPI). One full-page pass
(the base view), then recovery. Tesseract 5.5.0 in Docker, run on 2026-10-21.

**Reproduce:** `python experiments/E17-unread-ink-recovery/run.py` (about 2 minutes).

## Results

| | One pass | One pass + recovery |
|---|---|---|
| Word accuracy | 0.923 | **0.973** |
| Number accuracy | 0.818 | **0.943** |
| False-positive words | 1 | 1 |
| Recovered words: right / wrong | | 31 / 3 |
| Ink still unreadable after recovery | | 5 marks (10 pages) |

**The 3 wrong recoveries were all labels, not values:** "Date:" read as "Dat" (twice) and
"Qty" as "Qty,". The crop probably clipped the colon, or caught a neighbouring mark. No
amount, date or quantity was invented.

## What changed because of it

- **Recovery runs by default** in `read_page` (`recover=True`). Recovered words carry
  `method="recovered"`. Their agreement is support ÷ 3, so a 2-of-3 recovery stays below the
  readability policy's 0.75 and is reviewed; 3 of 3 counts as certain.
- **Ink that still can't be read is counted.** More than 2 such marks on a page triggers the
  review reason `unread_marks`. A starting threshold: these 10 clean pages had 5 in total.

## Caveats

- Clean synthetic pages only. E16 measures recovery on degraded receipt photos.
- The 2-of-3 rule has not been calibrated. On noisy pages, specks could produce agreeing
  garbage; the false-positive count in E16 is the check.
