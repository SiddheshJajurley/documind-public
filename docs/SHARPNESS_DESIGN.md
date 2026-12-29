# Design: a learned "too blurry" check

**Status:** experiment run (ADR-0060, 2026-11-06): no measure cleared AUROC 0.85, so no blur
retake was wired in. The follow-up recorded in ADR-0059.
Measured without OCR on the 200 CORD train study photos (with each photo's share of numbers read
right), bench-wild dev, bench-real dev and the bench-v1 dev photos and scans
(`scripts/sharpness_study.py`, outputs in `var/calibration/`).

## Why it is needed

Since ADR-0059, 15 degraded synthetic pages (mostly blurred) get review instead of a request for
a better photo. Blur has a retake reason, `too_blurry`, but its threshold
(`min_relative_sharpness`) is off. It is also never checked for scanned PDFs: the scan path does
not pass sharpness to `assess_readability`.

## What was measured

**1. Today's measure does not find bad real photos.** The measure is Laplacian variance divided
by contrast squared, and the table shows it as a detector of a CORD train photo with fewer than
70% of its numbers right:

| Measure | AUROC |
|---|---|
| relative sharpness (today) | 0.59 |
| the same, with the image resized to a fixed text height | 0.56 |
| a prototype "edge blur width in character heights" | 0.56 |

On real photos, misread numbers come mostly from something other than measurable blur: small
print, thermal fading, creases, glare. Seen agreement (ADR-0059) already finds those, at
AUROC 0.79.

**2. On synthetic scans, today's measure mixes blur with how much text a page has.** Relative
sharpness, at the 300 DPI render:

| Pages | Median |
|---|---|
| blur 2.0 | 0.00010 |
| clean 2- and 3-page invoices | 0.00025–0.00030 |
| "phone-like" | 0.00067 |
| noise + JPEG | 0.0036 |
| 100 DPI | 0.0090 |

Blurred pages are lowest, but clean multi-page invoices with sparse text sit only 2–3 times
higher. A threshold between them is close to both. My edge-width prototype could not tell blur
2.0 (0.060) from clean pages (0.062).

**Conclusion.** No measure I tried separates blur from clean pages reliably, so a threshold cannot
honestly be learned from these photos. The natural photos contain too little known blur to learn
from.

## Proposed: a controlled blur experiment on CORD train

Blur is only known when we make it.
1. **Photos.** 40 CORD train photos whose numbers were read well (at least 90% right in the
   ADR-0059 study).
2. **Blur.** Gaussian blur at 5 strengths relative to the text: σ = 0.03, 0.06, 0.09, 0.12 and
   0.15 times the character height. Plus the originals, 240 images in all.
3. **OCR.** Each image goes through the production photo pipeline, about 200 OCR runs, roughly
   50–60 minutes, logged, with the laptop kept awake. The keep-awake helper is fixed and tested
   first. Each number is matched to its CORD label, as in the study.
4. **Learn**, with `scripts/build_sharpness.py`:
   - at which blur strength reading collapses (fewer than 70% of numbers right, the ADR-0059
     definition);
   - which measure tracks that best (AUROC): relative sharpness, the same at a fixed text height,
     edge blur width, and the mean seen agreement already in place;
   - the threshold, by Youden's J as before.
5. **Wire it in** only if a measure separates well, meaning AUROC of at least 0.85 on the
   blurred set:
   - `too_blurry` becomes a hard retake for photos **and** scans;
   - the threshold is learned and stored in `lexicon/readability.json`.
6. **Check:**
   - the 6 blur-2.0 scans and the 5 "phone-like" scans of bench-v1 should return to retake;
   - bench-wild dev and bench-real dev must not gain retakes on photos whose numbers are read
     well (counted from the existing study and caches);
   - 0 accepted wrong.

**Possible outcome:** no measure passes the bar. Then I recommend keeping the check off and
recording why, because a blur check that sends readable real photos back would be worse than none.
That would be a finding, not a failure.

## Decisions for you

1. **Run the controlled blur experiment** (about 1 hour of OCR, learned from CORD train only)
   and wire the check in only if it clears AUROC 0.85 (recommended), or stop here and keep blur
   handled by review.
