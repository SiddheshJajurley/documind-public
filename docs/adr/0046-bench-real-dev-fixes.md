# ADR-0046: Four CPU fixes from bench-real dev: scans, whole-unit currencies, labels, CORD sub-items

- **Status:** Accepted (your decision, 2026-10-30: "Fix the CPU gaps on bench-real dev only (scans
  judged as photos, an amount locale setting, the SUB_TOTAL / TAX:VAT / BALANCE DUE labels, CORD
  sub-item rows in the gold), re-measure dev")
- **Date:** 2026-11-02

## Decision

1. **An image of a scanned page is read as a scan** (`pipeline/photo.py`, `looks_scanned`).
   - The test: at least 90% of the border band is white paper.
   - Measured: 50/50 FATURA renders and 1/100 CORD receipts pass (a flatbed scan); 0/45 of our
     synthetic photos.
   - A scan gets no outline search, no rectification and no cut-off check. A low-resolution scan is
     enlarged (up to 3×) and read again. The result's path is `scan_ocr`.
   - A crash for scans (the missing outline asked about competing regions) was found by the Phase 5
     smoke test and fixed, with a test.
2. **A currency with no cents** (`ExtractionSettings.decimal_hint="none"`, `--decimal none`,
   `DOCUMIND_DECIMAL`).
   - Dots and commas group thousands: "20.000" = 20000; "45.500,00" = 45500.
   - A value with real cents ("61,5", "12.30") is not an amount, so an OCR misread comes out missing,
     not wrong.
   - A context default carries it to the item reader too.
   - A benchmark manifest can set it per dataset (`settings`): CORD entries use it, FATURA's do
     not.
3. **Labels:**
   - "SUB_TOTAL" and "TAX:VAT": a mark between letters counts as a space, so "TAX:VAT" reads as the
     "tax vat" label;
   - "BALANCE DUE" means the total.
   - All 150 synthetic regression outputs are unchanged. **Caveat:** FATURA's test templates come
     from the same generator, so part of this gain will carry over to bench-real test because the
     tool is the same, not because the rules generalise.
4. **CORD gold:** a sub-item with its own printed price is an item row ("+ Ice 1.000"). 20 CORD
   labels changed. The test manifest was refrozen (939cfec1…) before it was ever run (0 runs
   logged).

## Consequences

bench-real dev, before → after (same settings, 2026-11-02):

| | Before | After |
|---|---|---|
| Micro F1 | 0.711 | **0.810** [0.767, 0.845] |
| FATURA subtotal / tax / total right | 0/35, 0/20, 35/50 | **35/35, 20/20, 49/50** |
| FATURA number / supplier right | 46/50, 16/40 | 47/50, 17/40 |
| CORD total / subtotal / tax right | 52/96, 38/66, 8/46 | 52/96, 37/66, 8/46 (wrong totals 20 → 17) |
| Retake requests | 126 | **99** (all 85 `document_cut_off` are CORD photos) |
| Accepted / **accepted wrong** | 0 / 0 | 0 / **0** |
| Item lists verified but wrong | 4 | 2 (CORD rows printed as "0") |
| Confidence: ECE / AUROC / wrong kept at 0.925 | 0.075 / 0.809 / 3.6% | 0.051 / 0.785 / 3.7% |

- **FATURA reads well now**, but nothing is accepted: its values are random, so the arithmetic
  fails by design (R-ARITH-002 in 34 documents).
- **CORD is held back by the photo itself**, not the reading rules: 85 receipts touch the frame
  and are judged cut off, and OCR still drops digits in amounts.
- The confidence model remains miscalibrated on real data.
- The next fixes are ranked in docs/RESEARCH_IMPROVEMENTS_2026-11.md: per-domain calibration, a
  content-based cut-off test, and agreement features.
