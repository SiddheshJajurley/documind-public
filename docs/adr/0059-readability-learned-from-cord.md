# ADR-0059: Unreadable numbers judged by seen agreement, threshold learned on CORD train

- **Status:** Accepted (your decision, 2026-11-05: "Commit part 2 as measured; record the
  synthetic blur trade-off and make a learned sharpness check the follow-up.")
- **Date:** 2026-11-05

## Context

The photo-level "numbers unreadable" retake fired when more than 30% of a page's numbers had OCR
agreement below 0.75. Both values were set on synthetic photos. On real photos the rule fired on
81–89% of pages and found bad photos at AUROC 0.44–0.60 (ADR-0058). The cause: agreement counts
a view that missed a word as disagreeing.

## Decision

1. **Seen agreement** (`ConsensusWord.seen_agreement`, computed in `consensus._decide`): the
   same weighted similarity as `agreement`, over the views that **read** the region. A view that
   missed it abstains. Recovered words use their reads' vote share. `agreement` itself is
   unchanged, as are the field-level checks and the calibration that use it.
2. **The study** (`scripts/readability_study.py`):
   - 200 CORD **train** photos were read with the production OCR setup;
   - each number was matched by position to the CORD word labelled there, and counted right
     when it has the same value ("12.000" = "12,000");
   - results: 2,393 labelled numbers, 78.7% right;
   - per number, AUROC as a predictor of a wrong number: **seen agreement 0.70**, today's
     agreement 0.63, engine confidence 0.58;
   - per photo (bad = fewer than 70% of its numbers right): **mean seen agreement 0.79–0.81**,
     today's rule 0.58–0.62, text height 0.47–0.53.
3. **The rule** (`ocr/readability.py`): `numbers_unreadable` when the mean seen agreement of the
   page's numbers is below **0.79**.
   - The threshold is learned by `scripts/build_readability.py`
     (`src/documind/lexicon/readability.json`), with Youden's J on CORD train.
   - It catches 74% of bad photos and flags 36% of good ones.
   - It stays a soft retake: it yields to the arithmetic (ADR-0058).

## Consequences

Full runs, 2026-11-05 (no OCR failures):

| | Retake | Review | Accepted | Accepted wrong | Micro F1 |
|---|---|---|---|---|---|
| bench-wild dev (before → after) | 83 → **62** | 15 → **38** | 0 → 0 | 0 → 0 | 0.571 → 0.579 |
| bench-real dev | 92 → **67** | 55 → **83** | 0 → 0 | 0 → 0 | 0.826 → 0.827 |
| bench-v1 dev (synthetic) | 18 → **0** | 90 → 108 | 105 → 105 | 0 → 0 | 0.949 → 0.952 |

The before numbers are the latest full runs (bench-wild after ADR-0057; bench-real and bench-v1
committed baselines), so part 1 (ADR-0058) is included in the change.

**The trade-off.** On the synthetic set, the 15 degraded scans and photos that were sent to
retake now go to review:
- blur 2.0: 6;
- "phone-like": 5;
- noise, far, folded, clear: 1 each.

10 of them have a wrong or missed field. None is accepted, so safety holds, but the reviewer now
gets a blurred page instead of a request for a better one. On real photos the learned rule is the
better detector. Blur needs its own measure: the sharpness check (`min_relative_sharpness`) is
off.

**Accepted as measured.** Real photos are what DocuMind must read well, and none of the synthetic
pages that moved is accepted.

## Follow-up: a learned sharpness check

Blur gets its own retake reason (`too_blurry`), learned from data like this rule, not typed:
- **Measure:** relative sharpness (`page.quality.relative_sharpness`) on photos whose numbers
  are labelled. Use the 200 CORD train photos already studied, plus blurred copies of CORD
  train photos, so the blur is known.
- **Learn:** `min_relative_sharpness`, the value that separates photos whose numbers are mostly
  misread.
- **Check:**
  - the 15 synthetic degraded photos above should return to retake;
  - bench-wild and bench-real dev must not lose reviews to retake without cause;
  - 0 accepted wrong.

## Reconsider when

- Real blurred photos with labels become available: refit `min_relative_sharpness` on them.
