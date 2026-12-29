# ADR-0056: A cut-off photo whose total the arithmetic confirms goes to review, not retake

- **Status:** Accepted (your decision 1, 2026-11-03, see ADR-0054)
- **Date:** 2026-11-04 (`uncut_action` and `_cut_but_complete` renamed `fallback_action` and
  `_complete_enough` by ADR-0058)

## Context

69 of 100 bench-wild dev phone photos were sent to retake as `document_cut_off`. A sample shows
that the detector is mostly right: these photos are cropped tight and the receipt runs off the
frame. What is lost is mostly a barcode, a footer, or letters at the sides. The figures are often
all there: on 19 of the 69, subtotal + tax = total checks out. Asking for a new photo of such a
receipt helps nobody.

## Decision

- `assess_readability` judges a cut photo as a whole page as well, and records the verdict it
  would get uncut (`ReadabilityReport.uncut_action`). Its reasons now include the uncut page's
  reasons, after `document_cut_off`.
- `extract._decide`: a cut photo goes to **human review** with `document_cut_off` among its
  reasons (`_cut_but_complete`) when both hold:
  - nothing but the cut calls for a retake (uncut: accept or review);
  - the total is confirmed by the arithmetic (R-ARITH-002, subtotal + tax, or R-ARITH-001, the
    items).

  Otherwise it is a retake, as before.
- A cut photo is **never accepted**: `document_cut_off` stays a review reason.
- A page combined from several (multi-page photos) has no uncut verdict and stays a retake.

## Consequences

- Field values do not change, since fields are read either way.
- **Full bench-wild dev run** (2026-11-04, all four phone-photo fixes):
  - retake 89 → **83**, review 11 → **15**; 2 rejected because of OCR timeouts while the laptop
    slept;
  - 0 accepted, so 0 accepted wrong.
- **Fewer moved than the 19 expected.** A cut photo's reasons now include the uncut page's, and
  that shows the larger blocker: **`numbers_unreadable` on 73 of 100 photos**. Too many of the
  digits are read differently by the OCR views, so those photos are a retake whether cut or not.
  This is the next problem to measure on phone photos.
- Tests: a cut photo with a confirmed total goes to review. One that is also blurry, or whose
  total is not confirmed, stays a retake, and none is ever accepted.

## Reconsider when

- A cut loses a line *after* the total that changes what is due (a tip, a second total). The
  arithmetic would still pass on the printed part. This is why the case is review, never accept.
