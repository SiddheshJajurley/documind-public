# ADR-0071: One manifest hash and one page rendering on every platform

- **Status:** Accepted (sprint 1, S2)
- **Date:** 2026-11-14

## Context

The first CI run on a clean Linux runner (PR #2, run 43611955056) failed 4 tests that pass on
the development laptop (Windows). Both causes were platform differences that local runs hid.

**1. Frozen manifest hashes.** The integrity check of the frozen test splits hashed the raw
bytes of each manifest. This Windows checkout stores text files with CRLF line endings
(`core.autocrlf=true`, no `.gitattributes`), and the `make_bench_*` scripts write them with CRLF
too (Python's text mode on Windows). Git stores LF. So one manifest had two hashes, and
`eval/manifests/FROZEN` held the CRLF ones:

| Manifest | Recorded (CRLF, before) | Canonical (LF, git's bytes, CI's value) |
|---|---|---|
| bench-v0-test.jsonl | `7a61d115a1ea…` | `12536f1b7edb…` |
| bench-v1-test.jsonl | `0defa7481add…` | `da7528ce462c…` |
| bench-real-test.jsonl | `939cfec112f8…` | `9ed50b7ea38e…` |
| bench-wild-test.jsonl | `8591143775ea…` | `faa53fc8d222…` |

The content of the four test splits is unchanged; only how their hash is taken changes.
Evaluation reports written before this ADR record the CRLF value as `manifest_sha256`.

**2. Page rendering.** PDFs that use an unembedded standard font (the synthetic invoices use
Helvetica, Times-Roman or Courier) were drawn with the host's fonts on Windows (Arial, Times New
Roman) and with PDFium's built-in fonts on Linux. One page, two images: the synthetic invoice of
the OCR consensus test read at 98.1% of words on Windows and 94.3% in the production image
(`documind/app`, Linux), exactly what CI measured. Tesseract (5.5.0) and Leptonica (1.86.0) were
the same on both. So **benchmark numbers for rendered PDFs measured on this laptop were not
what production does.**

A latent production risk came with cause 1: `docker/prod/backup.sh` is mounted from this
Windows checkout into a Linux container. Its working copy was LF only because git had not
rewritten it; the next pull that changed it would have written CRLF and broken `sh`.

## Decision

- `documind.evaluation.manifests.canonical_sha256`: a manifest's hash over its content with
  CRLF turned into LF (git's bytes). The harness's `manifest_sha256`, the frozen-split tests and
  the `make_bench_*` scripts use it. `FROZEN` holds the canonical values above.
- `.gitattributes`: LF in every checkout for `*.sh`, `eval/manifests/*.jsonl`,
  `eval/manifests/FROZEN` and `docker/prod/Caddyfile`. Narrow on purpose: it does not rewrite
  other files in existing working copies.
- `documind.pdf.text_layer` clears PDFium's system font lookup at import
  (`FPDF_SetSystemFontInfo(None)`), so every platform renders with PDFium's built-in fonts, as
  production already did. Checked: Windows then renders the test invoice byte for byte as the
  production image (`b23ad60f…`); Linux renders the same with or without it.

## Consequences

- CI and local runs measure the same thing; local runs now measure what production does.
- Benchmark runs on Windows after this change may differ from earlier Windows runs for
  documents rendered from PDFs; earlier numbers were Windows-font numbers. Re-running the
  benchmarks in the production image is sprint 2's first evaluation task.
- Real PDFs that use an unembedded *non-standard* font now render on Windows with PDFium's
  substitute, as they already did in production.
- `tests/unit/test_rendering_platform.py` pins the rendered image of one invoice per standard
  font, taken in the production image. A pypdfium2 upgrade may change them: retake them there.

## The OCR consensus test's bar: re-baselined to 94% (owner's decision, 2026-11-14)

With identical rendering, `test_consensus_reads_a_clean_invoice` measures 94.3% (50 of 53
words) on every platform: Windows after this change, the production image and CI. Its bar of
95% was only ever met with Windows' fonts, a rendering production never used. The owner chose
to re-baseline it to 94% ("a green CI that accurately represents production behaviour rather
than a permanently red CI enforcing a historically incorrect baseline").

- `OCR_CONSENSUS_BAR = 0.94` in `tests/integration/test_tesseract_engine.py`; no other
  threshold changed.
- `test_the_bar_fails_on_one_more_misread_word`: one more misread word on the same page (49 of
  53, 0.925) falls below the bar, so the test still catches a regression.
- Improving OCR on PDFium's built-in fonts is sprint 2 work, measured in the production image.

## Verified by

- `tests/unit/test_rendering_platform.py`: passes on Windows with the change, fails without it.
- The frozen-split tests pass with the canonical hashes, which equal CI's computed values.
