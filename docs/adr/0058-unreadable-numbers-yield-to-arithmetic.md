# ADR-0058: "Numbers unreadable" yields to the arithmetic, like a cut-off photo

- **Status:** Accepted (your decision, 2026-11-05: "Yes: build part 1 now, then do part 2 (learn
  the readability thresholds from 200 CORD train photos).")
- **Date:** 2026-11-05

## Context

A photo was sent to retake when more than 30% of its words with a digit were *uncertain* (OCR
agreement below 0.75, or settled by best confidence, a character vote or one view). Both
thresholds were set on synthetic photos. On real photos
([UNREADABLE_NUMBERS_DESIGN.md](../UNREADABLE_NUMBERS_DESIGN.md)):
- bench-wild dev: 81 of 100 photos are over the line, and CORD dev 89 of 100;
- "uncertain" amounts are right 93.1% (bench-wild) and 92.6% (CORD) of the time, as often as
  "certain" ones;
- as a detector of photos whose amounts are mostly wrong, the share scores AUROC 0.44.

The cause: agreement is divided by the weight of all the page's views, so a view that missed a
word counts as disagreeing.

## Decision

- `assess_readability` separates two kinds of retake.
  - **Soft**, which the figures can overrule:
    - `document_cut_off` (ADR-0056);
    - `numbers_unreadable`.

    A soft retake carries `fallback_action = HUMAN_REVIEW`. Its reasons include the page's
    review reasons.
  - **Hard**, which comes from the image itself:
    - no text;
    - `insufficient_resolution`;
    - too blurry;
    - no numbers.

    A hard retake has no fallback.
- `extract._complete_enough` (formerly `_cut_but_complete`): a soft retake whose total the
  arithmetic confirms (R-ARITH-002 or R-ARITH-001) goes to **review**, with the soft reason in
  the decision. It is never accepted.
- `ReadabilityReport.uncut_action` (ADR-0056) is renamed `fallback_action`.
- The thresholds themselves are not changed here. Part 2 learns them from CORD train
  (ADR-0059).

## Consequences

- Field values do not change.
- From the cached OCR: about 20–25 of the 100 bench-wild dev photos, and 13 CORD dev photos,
  have a soft retake and a confirmed total. These move from retake to review; the full run with
  part 2 measures the exact number.
- **Tests:** a soft retake carries a fallback and a hard one does not. Unreadable numbers with a
  confirmed total go to review; without one they stay a retake. 588 tests pass.
