# ADR-0023: Multi-view OCR consensus to raise accuracy with a small engine

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

The baseline OCR engine (Tesseract, ADR-0005) runs on CPU, but one pass on a degraded page makes
errors that matter for invoices:
- In the Phase 0 spike it dropped two single-digit quantities.
- Blur, low resolution and noise cause digit and separator errors.

No one preprocessing recipe is best for every word. Enlarging helps tiny digits, and binarizing
helps faded print but can break thin strokes. You asked for a way to get good accuracy from a
small model, including a clustering approach.

## Alternatives

| Option | For | Against |
|---|---|---|
| One fixed preprocessing recipe | Cheapest: one OCR pass | Whatever it gets wrong stays wrong |
| Several views; keep the view with the highest mean confidence | Simple | Picks one view for the whole page, while the best view differs word by word; engine confidence is not calibrated |
| **Several views, then word-level clustering and voting, with character-level voting when all readings differ** | Errors that differ between views cancel out. Isolated tokens found by any view are recovered. Agreement becomes a second confidence signal. Works with any engine behind `OcrEngine`. | N times the OCR cost. It cannot fix errors that every view makes (correlated errors). |
| Multi-engine ensemble (Tesseract + RapidOCR + docTR) | More independent errors, so a better vote | More dependencies; deferred to E01. The same consensus code applies, with engines as views. |
| A learned fusion model | Could learn view reliabilities | Needs labeled data we don't have yet; a Phase 5 option |

## Decision

Implement multi-view consensus (`documind.ocr.consensus`, `documind.imaging.views`):

1. **Choose views from measured quality** (`plan_views`):
   - Every page gets 2 passes: the original, and sparse-text mode.
   - Enlarged views are added for blur or small text, a denoised view for noise, and a
     contrast + threshold view for faded print.
2. **Cluster** words from different views that share a line and a horizontal span
   (union-find over overlap links).
3. **Vote** per region:
   - unanimous, else majority, else a character-level vote around the weighted medoid, else the
     best confidence;
   - with a small plausibility bonus for well-formed amounts and dates;
   - dropping single-view readings below confidence 0.6.
4. **Keep the evidence.** Every output word records its method, support, agreement, alternative
   readings, and whether its box is a real word box or an estimate.

## Rationale

- Voting over independent errors is the oldest reliable way to get accuracy from weak
  recognizers (ROVER, Fiscus 1997, did this for speech recognition; cited from my knowledge, not
  re-checked this session).
- It keeps the engine small and on CPU.
- It fits the evidence model: alternatives and agreement are recorded, not hidden.

## Consequences

- **OCR time grows with the number of views.**
  - Clean pages cost 2 passes; degraded pages up to 5–7.
  - The next optimization is to re-read only *uncertain regions* (crops of low-agreement lines)
    with extra views, instead of whole pages.
- **Agreement is not proof** (EDGE_CASES.md #15). Views from one engine share failure modes.
  Validation rules and evaluation remain the guard.
- **The quality thresholds in `plan_views` are starting points.** They must be set from E15
  measurements, not by eye.

## Verified facts relied on

- Tesseract 5.5.0's own `--help-psm`, run on 2026-10-21:
  - mode 3: "Fully automatic page segmentation, but no OSD. (Default)";
  - mode 11: "Sparse text. Find as much text as possible in no particular order."
- OCR-6 (Tesseract TSV output with word boxes and confidences).

## Reconsider when

- E15 shows no gain over one pass at equal or lower cost.
- A second engine is added (E01): engines become views, and view weights should be fitted on
  the dev set.
- Labeled data allows a learned fusion model to be compared against voting.

## Validating experiment

**E15** (`experiments/E15-multiview-consensus/`):
- 10 synthetic invoices under 6 degradations.
- One pass vs two passes vs adaptive views vs all views.
- Measures word accuracy, numeric accuracy, key-value accuracy, false positives and OCR time,
  with a paired bootstrap interval.

## Results and amendments (2026-10-21, after E15 and E17)

**Measured:**
- All views beat one pass on all six damage types (95% intervals exclude zero). Word
  accuracy:
  - clean: 0.923 → 0.944;
  - 100 DPI: 0.863 → 0.939;
  - phone-like: 0.818 → 0.884.
- Words every view agreed on were right 98–100% of the time; words with agreement below 0.5
  were right only 19–55% of the time.

**Amendments to the decision:**
1. **Character voting is off by default.** It produced 0 correct words out of 55. The
   fallback for 3+ different readings is the best-scored reading, marked uncertain.
2. **Unread-ink recovery is added** (E17). Ink that no view read is cropped and read on its
   own, three ways, and accepted on 2-of-3 agreement. On clean invoices, number accuracy rose
   0.818 → 0.943, with no amount invented.
3. **The planning rules were corrected from the measurements:**
   - contrast is now ink vs paper, not the gray-level standard deviation;
   - blur is relative to contrast;
   - noisy pages are never thresholded (that view cost 23 s per page and read nothing);
   - enlargement is 2–4×, from the measured text height.
4. **Cost:**
   - All views cost 5–9× one pass (up to 45 s per page when thresholding noisy pages, now
     prevented).
   - The persistent Tesseract container cuts per-call overhead from 0.70–0.88 s to
     0.29–0.35 s.
   - Pages can be processed in parallel.
   - Next: re-read only uncertain regions instead of whole enlarged pages.

Details: `experiments/E15-multiview-consensus/README.md`,
`experiments/E17-unread-ink-recovery/README.md`.
