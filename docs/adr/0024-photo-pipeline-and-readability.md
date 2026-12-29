# ADR-0024: Photo pipeline with an explicit readability verdict (accept / review / retake)

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

Your first milestone is long receipts photographed with a phone (Cases A, B and C).

- **Case A:** a clear photo.
- **Case B:** a receipt photographed from a distance. When the photo lacks detail, the
  system must say so instead of inventing values.
- **Case C:** a blurry, faded or folded receipt. When important fields stay uncertain, the
  system asks for another photo or for human verification.

The design so far assumed flat scans. A photo adds the table around the paper, perspective,
rotation, a possibly cut-off receipt, and other papers in view.

## Alternatives

| Option | For | Against |
|---|---|---|
| OCR the photo as it is | Simple | Perspective and table texture hurt OCR; evidence boxes can't be drawn on a flat page |
| A document-scanning VLM or a commercial capture SDK | Strong capture | Against the local-first and license policy; a black box |
| **Classical pipeline:** paper outline → homography flattening at native resolution → orientation detection → quality-driven views → consensus + recovery → **a readability verdict with reason codes** | Every step measurable and testable; works on CPU; boxes map back exactly to the original photo | Hand-set thresholds that need calibration; no dewarping of curled paper |

## Decision

The classical pipeline (`documind.pipeline.photo.read_photo`). The verdict is one of:
- **retake_photo**, with a reason: `document_cut_off`, `insufficient_resolution`,
  `no_text_found`, `no_numbers_found` or `numbers_unreadable`;
- **human_review**, with a reason: `uncertain_numbers`, `marginal_resolution`,
  `unread_marks`, `multiple_documents` or `document_outline_not_found`;
- **accept**.

The decision rests on two kinds of evidence:
1. **Captured detail:** text height in the photo's own pixels, measured *before*
   enlargement.
2. **Agreement between views on the numbers.**

## Rationale

- "Retake" is a legitimate, honest output. Software cannot recover detail the camera never
  captured. Saying so beats a plausible guess, which is your requirement for Case B.
- Agreement as the uncertainty signal is backed by E15: unanimous words were 98–100% correct,
  low-agreement words 19–55%.

## Consequences

- **The thresholds are starting points** (8 px minimum text height, 0.75 agreement, 2 unread
  marks). E16 measures what they do on synthetic photos; real photos must re-check them.
- **This is a page-level verdict.** Field extraction (Phase 3) adds "is the *total* certain?"
  on top. A page can be accepted here and still have its total sent to review there.
- **Scans and screenshots have no table around the paper.** They should go through
  `read_page` directly; through `read_photo` they get `document_outline_not_found` (review).

## Verified facts relied on

- Tesseract 5.5.0's orientation detection (mode 0), checked in the Phase 0 spike and through
  `--help-psm`.
- Pillow's EXIF transpose and decompression-bomb guard (IMG-2).

## Reconsider when

- Real photos show a different relationship between text height and accuracy than the
  synthetic ones.
- Curled or crumpled receipts become common: add dewarping.
- A capture app can give live feedback ("move closer"). Then the same checks run before the
  photo is taken.

## Validating experiment

**E16** (`experiments/E16-receipt-photos/`):
- 15 scenarios × 8 receipts: Cases A, B (four distances, including a 34-item long receipt)
  and C (blur, motion blur, faded with shadow, folded, combined), severe perspective, upside
  down, sideways, cut off, two receipts.
- **The safety metric:** photos accepted while a key value (total, subtotal, tax, date) was
  wrong. It must be 0.
