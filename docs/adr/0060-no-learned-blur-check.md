# ADR-0060: No blur retake: a controlled experiment found no measure good enough

- **Status:** Accepted (your decision, 2026-11-06: "Yes: run the controlled blur experiment on 40
  CORD train photos, and wire the check in only if it clears AUROC 0.85.")
- **Date:** 2026-11-06

## Context

Since ADR-0059, degraded synthetic pages, mostly blurred, go to review instead of retake. The
`too_blurry` retake exists, but its threshold (`min_relative_sharpness`) is off, and scans never
pass their sharpness to it. Measured without OCR
([SHARPNESS_DESIGN.md](../SHARPNESS_DESIGN.md)), no sharpness measure found bad real photos
(AUROC 0.56–0.59). Today's measure also mixed blur with how much text a page has. The natural
photos contain too little known blur to learn from, so blur was made on purpose.

## Decision

**The experiment** (`scripts/blur_study.py`):
- 40 CORD train photos whose numbers were read well (at least 90% right in the ADR-0059 study);
- each read as it is and with Gaussian blur of σ = 0.03 to 0.15 times its character height;
- 240 images through the production photo pipeline, each number checked against its CORD label
  by value;
- 231 images had at least 3 labelled numbers; no OCR failure.

**What it found:**

| Blur σ (× character height) | 0 | 0.03 | 0.06 | 0.09 | 0.12 | 0.15 |
|---|---|---|---|---|---|---|
| Numbers right (mean) | 0.98 | 0.96 | 0.95 | 0.89 | 0.89 | 0.85 |
| Photos with < 70% right | 0 | 1 | 1 | 4 | 4 | 5 |
| Relative sharpness (median) | 0.059 | 0.048 | 0.016 | 0.0049 | 0.0030 | 0.0024 |

- **Reading does not collapse.** Even at σ = 0.15 character heights, the strongest blur tried,
  85% of numbers are still right on average. Only 15 of 231 images become bad.
- **No measure clears the bar** of AUROC 0.85 for spotting those 15:

  | Measure | AUROC |
  |---|---|
  | mean seen agreement | 0.73 |
  | relative sharpness | 0.70 |
  | relative sharpness at a fixed text height | 0.68 |
  | edge blur width | 0.62 |

- So, as agreed, **no blur retake is wired in.** `min_relative_sharpness` stays off. A check this
  weak would send readable photos back more often than it catches bad ones.

**Kept for later use:**
- `scripts/blur_study.py`, `scripts/sharpness_study.py` (measures, no OCR);
- `scripts/keep_awake.ps1`: holds Windows awake while a marker file exists, through
  SetThreadExecutionState, without changing any setting. It was tested on this run: held for the
  hour, released at the end.

## Consequences

- The 15 degraded synthetic pages stay in review (ADR-0059), never accepted. Relative sharpness
  falls by about 25 times across the blur range, yet reading falls only from 98% to 85%. So
  what goes wrong on those synthetic pages is not blur alone; the synthetic degradations combine
  blur with other damage.
- **Blur on real photos is handled where it shows:**
  - wrong numbers fail the arithmetic;
  - seen agreement flags the page (ADR-0059);
  - a review shows the image.

## Reconsider when

- Real photos with labelled numbers that are blurred badly enough to defeat OCR become available:
  run `scripts/blur_study.py`'s analysis on them.
- A better blur measure is proposed: score it on `var/calibration/blur_cord_train.jsonl` first.
