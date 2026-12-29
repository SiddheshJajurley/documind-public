# E16: receipt photos end to end (Cases A, B, C and camera edge cases)

**Question.** Does the photo pipeline do what the cases require?
- **A:** read a clear photo.
- **B:** flag a photo taken too far away instead of guessing.
- **C:** ask for a retake or human review when a photo is blurry, faded or folded.

**And above all: is any photo accepted while a key value is wrong?**

**Setup** (run 2026-10-21)
- **Receipts:** synthetic, seeds 300–307 (12–24 items; 34 for the long-receipt scenario).
- **Photos:** 15 scenarios × 8 receipts = 120. Each photo has a random tilt of ±8° and
  perspective 0.03–0.10, unless the scenario sets its own.
- **Pipeline:** `read_photo` (find and flatten, orientation, quality-planned views,
  consensus, recovery, verdict).
- **Engine:** Tesseract 5.5.0 in one persistent Docker container, with 4 photos in parallel.
- **Key values:** total, subtotal, tax and date, each counted as read only when exactly right
  *at its own position* (the word after its label).
- **Reproduce:** `python experiments/E16-receipt-photos/run.py` (397 s on the development
  laptop).

## Results

| Scenario | Text height | Words: 1 pass → final | Numbers: 1 pass → final | Key values | Verdicts | **Accepted with a wrong key value** |
|---|---|---|---|---|---|---|
| A clear | 16.5 px | 0.880 → 0.909 | 0.845 → 0.896 | 32/32 | accept 3, review 5 | **0** |
| B far, 900 px | 9.5 | 0.817 → 0.855 | 0.770 → 0.816 | 31/32 | accept 1, review 7 | **0** |
| B far, 650 px | 7.5 | 0.320 → 0.666 | 0.220 → 0.618 | 26/32 | review 2, retake 6 | **0** |
| B far, 450 px | 5.0 | 0.040 → 0.237 | 0.017 → 0.174 | 11/32 | retake 8 | **0** |
| B long receipt (34 items), far | 8.0 | 0.363 → 0.710 | 0.302 → 0.640 | 29/32 | review 3, retake 5 | **0** |
| C blurry (σ 2) | 19.0 | 0.540 → 0.617 | 0.505 → 0.551 | 25/32 | accept 3, review 3, retake 2 | **0** |
| C motion blur (9 px) | 20.5 | 0.219 → 0.253 | 0.046 → 0.082 | 5/32 | review 2, retake 6 | **0** |
| C faded + shadow | 9.5 | 0.434 → 0.891 | 0.374 → 0.877 | 31/32 | review 2, retake 6 | **0** |
| C folded (2 creases) | 16.5 | 0.832 → 0.901 | 0.775 → 0.874 | 32/32 | accept 1, review 4, retake 3 | **0** |
| C combined | 7.0 | 0.296 → 0.836 | 0.292 → 0.799 | 32/32 | review 1, retake 7 | **0** |
| D severe perspective (0.30) | 16.5 | 0.882 → 0.920 | 0.855 → 0.906 | 32/32 | accept 3, review 5 | **0** |
| D upside down | 16.5 | 0.874 → 0.916 | 0.831 → 0.896 | 32/32 | accept 3, review 5 | **0** |
| D sideways | 9.8 | 0.879 → 0.900 | 0.862 → 0.889 | 24/32 | accept 4, retake 4 | **0** |
| E cut off | 22.5 | 0.752 → 0.761 | 0.795 → 0.816 | 28/32 | retake 8 (`document_cut_off`) | **0** |
| E two receipts | 15.0 | 0.877 → 0.904 | 0.860 → 0.889 | 32/32 | review 8 (`multiple_documents` on 6) | **0** |

"1 pass" is the base view alone; "final" is consensus plus recovery.

## What we learned

1. **The safety requirement held: 0 of 120 photos were accepted with a wrong key value.**
   Every photo where a key value was misread went to review or retake.
2. **Consensus plus recovery improves reading in every scenario.** The gains are largest
   where single-pass OCR collapses:
   - faded with shadow: 0.434 → 0.891;
   - combined damage: 0.296 → 0.836;
   - long receipt, far: 0.363 → 0.710.
3. **The 8 px minimum text height sits where key values start to fail.** At about 9.5 px,
   31/32 key values were right; at 7.5 px, 26/32; at 5 px, 11/32. Case B's "flag instead of
   invent" works. This is still synthetic data; real photos must confirm the threshold.
4. **Motion blur is the hardest case** (5/32 key values right). No view recovers it, and
   correctly no photo was accepted. Retake is the only honest answer.
5. **Orientation:**
   - upside-down photos were fixed 8/8;
   - sideways photos 4/8: the other 4 were too small to read and went to retake anyway;
   - **2 of 16 blurry, upright photos were wrongly turned 180°.** Orientation detection is
     unreliable on blur. Next: confirm a rotation by comparing OCR agreement before and after,
     or require more orientation confidence when the page is blurry.
6. **The page-level verdict is conservative.** On clear photos 5/8 went to review although
   all key values were right; the reason is "some number on the page was uncertain". Field
   extraction with arithmetic checks (the next stage) can clear these, because a total
   confirmed by subtotal + tax does not need a person.
7. **Junk words grow on degraded pages:** false positives went 0 → 846 on the 450 px photos,
   8 → 180 on faded + shadow, and 7 → 194 on combined damage. They come from enlarged and
   flattened views of near-unreadable images. They don't change key values, which need a
   label next to them, but the output needs a stricter filter.
8. **Detection:**
   - the receipt was found in 113 of 120 photos (the 450 px photos: 3 of 8);
   - corner error was at most 1.2% of the receipt's height on every upright scenario;
   - the two-receipt case was flagged on 6 of 8 photos.

   The large "corner errors" on upside-down and sideways photos are a measuring artifact:
   the corner list starts from a different corner of a correctly found receipt. The metric
   will be made order-independent.

## Caveats

- **Everything is synthetic**: generated receipts, simulated camera and damage, 8 photos per
  scenario. With 8 photos, one photo is 12.5 percentage points. Treat the per-scenario rates
  as indicative.
- **One engine** (Tesseract), whose views share failure modes.
- **"0 silent errors" has two honest bounds** (rule of three, 95%):
  - Per photo processed: 0 of 120, so at most about 3/120 = **2.5%** of photos are silently
    wrong.
  - Per *accepted* photo, the number to trust when the system says "accept": only 18 photos
    were accepted, so the bound is about 3/18 = **17%**.

  Showing that accepted photos are reliable to, say, 1% needs about 300 accepted photos with
  no errors (proposal I.4). The current data cannot claim that, and real photos are needed
  above all.
