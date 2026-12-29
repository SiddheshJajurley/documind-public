# E15: multi-view OCR consensus on degraded invoices

**Question.** Does reading a page through several processed views and voting word by word
(ADR-0023) beat one Tesseract pass? On which kinds of damage, and at what cost?

**Setup** (run 2026-10-21; re-scored the same day from cached OCR after a ground-truth fix)
- **Pages:** 10 synthetic invoices (seeds 100–109; Helvetica, Times and Courier; 8–11 pt;
  2–6 line items), rendered at 200 DPI.
- **Damage:** six conditions (clean, Gaussian blur 1.2 and 2.0, 100 DPI, noise σ20 + JPEG
  q35, and "phone-like" = blur 1.5 + 0.6 scale + noise σ10 + JPEG q50).
- **Engine:** Tesseract 5.5.0 in Docker on the development laptop (i5-1335U, CPU only).
- **Views:** 7 (base, sparse-text mode, 2× enlarged, 2× + sharpen, 2× sparse, contrast +
  threshold, denoise). Every view is OCR'd once; each strategy is scored from the cache.
- **Metrics:** proposal section I.2. The interval is a 95% paired bootstrap over pages on the
  difference in word accuracy.

**Reproduce:**
- `python experiments/E15-multiview-consensus/run.py` (about 30 min; OCR is cached in `output/ocr.json`).
- `python experiments/E15-multiview-consensus/run.py --reuse` re-scores from the cache.

## Results

Word accuracy (exact match per word); "numbers" is accuracy over words containing a digit.

| Damage | One pass | Base + sparse | All 7 views | Best single view | Improvement, all vs one (95% CI) | Numbers: one pass → all | Time per page: one / all |
|---|---|---|---|---|---|---|---|
| clean | 0.923 | 0.927 | **0.944** | 0.937 (2× enlarged) | +0.2 … +4.4 pts | 0.818 → 0.858 | 1.0 s / 8.9 s |
| blur 1.2 | 0.918 | 0.921 | **0.927** | 0.934 (2× sharpened) | +0.3 … +1.7 | 0.834 → 0.838 | 0.9 / 8.2 |
| blur 2.0 | 0.795 | 0.829 | **0.852** | 0.842 (2× sharpened) | +2.3 … +9.3 | 0.733 → 0.765 | 0.7 / 7.3 |
| 100 DPI | 0.863 | 0.899 | **0.939** | 0.927 (2× enlarged) | +4.4 … +11.1 | 0.757 → 0.862 | 0.5 / 5.1 |
| noise + JPEG | 0.907 | 0.921 | **0.934** | 0.918 (denoise) | +0.9 … +4.8 | 0.789 → 0.838 | 1.6 / **45.2** |
| phone-like | 0.818 | 0.844 | **0.884** | 0.860 (2× enlarged) | +3.2 … +11.2 | 0.733 → 0.798 | 1.1 / 11.1 |

Key values (invoice number, both dates, subtotal, tax, total) read exactly: 60/60 for every
strategy on clean pages; 55–58/60 on the hard conditions with all views.

**Is agreement a usable confidence signal?** (all views; is each output word right?)

| Damage | All views agreed | Agreement < 0.5 |
|---|---|---|
| clean | 539/539 = 1.000 | 12/30 = 0.40 |
| blur 2.0 | 403/407 = 0.990 | 12/35 = 0.34 |
| 100 DPI | 474/474 = 1.000 | 11/24 = 0.46 |
| phone-like | 43/43 = 1.000 | 22/40 = 0.55 |

## What we learned, and what changed because of it

1. **Consensus helps on every kind of damage measured.** No interval includes zero. It helps
   most on low resolution and phone-like images (about +7 points); on clean pages the gain is
   small.
2. **Agreement predicts correctness.** Words all views agree on are almost always right;
   low-agreement words are wrong more often than right. This is what the readability verdict
   uses (`ocr/readability.py`).
3. **The character-level vote failed: 0 correct out of 55** across all conditions. Real OCR
   disagreements differ in word splitting and in garbage characters, not in independent
   per-character slips. **It is now off by default** (`ConsensusConfig.character_vote=False`)
   and kept only as an experiment.
4. **"Contrast" was measured wrongly.** The gray-level standard deviation is low on every
   clean page (mostly white paper), so the threshold view ran everywhere. On noisy pages it
   turned noise into specks: 0.002 word accuracy at 23 s per page. Fixed:
   - contrast is now paper brightness minus ink brightness;
   - noisy pages are never thresholded;
   - the blur measure is divided by contrast², so fading alone no longer looks like blur.
5. **A ground-truth bug, found by looking at errors one by one.** The first scoring gave
   0.80 on clean pages. Two-thirds of that gap was our PDF text layer splitting Courier
   words ("336.05" → "336." + "05"). That is a product bug as well as an evaluation bug;
   fixed and tested on all three fonts.
6. **The largest remaining error on clean pages is isolated single-digit quantities**,
   dropped or read as letters ("9"→"O", "4"→"HP"). That led to E17.
7. **More views also bring more junk words** (5–11 false positives against 0–3 for one pass).
   The single-view confidence filter needs tightening. Open.

## Caveats

- **Synthetic pages, standard PDF fonts, one engine.** Views from one engine share failure
  modes: 11 words that every view agreed on were still wrong. Real scans, real fonts and a
  second engine (E01) are the next test of these numbers.
- **The quality thresholds were set by measuring one of these same invoices.** They have not
  yet been checked on independent data.
- **Times include about 1 s of Docker start-up per OCR call**, the pre-optimization setup.
  `TesseractEngine(persistent=True)` measures 0.29–0.35 s instead of 0.70–0.88 s.
- **The "adaptive" row uses the planning rules as they were when the OCR ran**, frozen in
  `run.py`. The library's rules have since changed (2–4× enlargement, a flattening view, the
  contrast fix), and E16 measures them.
