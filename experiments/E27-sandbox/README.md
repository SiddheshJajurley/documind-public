# E27: do hostile files fail fast, and does the worker survive them?

**Question.** Stage 2.5 ([docs/SANDBOX_DESIGN.md](../../docs/SANDBOX_DESIGN.md)) parses files in
a limited child process, guards the render size and caps job runs. Does every hostile file get
the right outcome, within bounded time and memory, without taking the worker down?

**Setup** (2026-10-22)
- **Files:** the 20 files of `documind.synth.hostile_files` (size, decompression, structure,
  lies, cost), plus 3 sandbox test hooks (a 60 s hang, a crash with exit code 139, a 4 GB
  allocation).
- **Where:** inside the app image (Linux, as the worker), capped at 4 GB like the worker.
- **How:** each case in its own worker-like process: the full pipeline (default OCR) with a
  fresh `Sandbox`, then a clean invoice through the *same* sandbox and OCR engine.
- **Reproduce:** see the command in `run.py`. Report: `output/report.json`.

## Results

| File | Outcome | Seconds* | Parser peak | Worker peak | Clean invoice after |
|---|---|---|---|---|---|
| page_6000pt | ok (rendered at 75.9 DPI) | 7.4 | 327 MB | 137 MB | ✓ |
| page_14400pt | page_too_large | 3.1 | 60 MB | 89 MB | ✓ |
| blank_page_3000pt_scan | ok (scan, retake) | 33.0 | 365 MB | 896 MB | ✓ |
| sliver_1x50000pt | page_too_large | 3.4 | 60 MB | 89 MB | ✓ |
| pdf_image_bomb_30000px | ok (scan, retake) | 20.5 | 172 MB | 584 MB | ✓ |
| png_100mp | image_too_large | 3.6 | 60 MB | 89 MB | ✓ |
| jpeg_declares_60000px | image_too_large | 2.5 | 61 MB | 89 MB | ✓ |
| page_tree_loop | corrupt_pdf | 4.9 | 59 MB | 89 MB | ✓ |
| recursive_form | ok | 4.8 | 86 MB | 98 MB | ✓ |
| nesting_100k | ok | 4.5 | 86 MB | 99 MB | ✓ |
| xref_past_end | ok (PDFium repairs it) | 4.5 | 86 MB | 96 MB | ✓ |
| zero_pages | corrupt_pdf | 3.2 | 59 MB | 89 MB | ✓ |
| encrypted | encrypted_pdf | 3.0 | 60 MB | 89 MB | ✓ |
| pdf_header_jpeg_body | corrupt_pdf | 3.7 | 61 MB | 90 MB | ✓ |
| png_signature_pdf_body | corrupt_image | 3.7 | 62 MB | 89 MB | ✓ |
| truncated_pdf | corrupt_pdf | 3.5 | 60 MB | 89 MB | ✓ |
| truncated_jpeg | corrupt_image | 4.6 | 61 MB | 90 MB | ✓ |
| truncated_png | corrupt_image | 3.8 | 61 MB | 89 MB | ✓ |
| not_a_document | unsupported_format | 0.0 | (not parsed) | 89 MB | ✓ |
| one_million_operations | ok (scan, retake) | 21.1 | 495 MB | 598 MB | ✓ |
| hook: hang 60 s | parse_timeout | 30.1 | | 89 MB | ✓ |
| hook: crash (exit 139) | parser_crashed | 3.2 | | 89 MB | ✓ |
| hook: allocate 4 GB | too_complex | 3.5 | 60 MB | 90 MB | ✓ |

\* Each case starts a fresh parser child (about 3 s here); a real worker starts it once and
reuses it for 50 files, so a rejection itself takes milliseconds.

**Summary: 23 of 23 correct outcomes; the worker survived all 23 and processed the clean
invoice correctly after each.** Largest parser peak 495 MB (limit: 1.5 GB of growth); largest
worker peak 896 MB (OCR of a 40-megapixel blank page; the container cap is 4 GB).

**Before Stage 2.5** (same image, 3 GB cap; `var/probe/probe.py`): the 6000 pt page took 19 s and
1.9 GB; the 14400 pt page was killed for memory, which in the worker becomes an endless
re-queue loop.

## What we learned

1. **The size guard alone fixes the measured danger:** the worst files are tiny PDFs declaring
   huge pages. Lowering the DPI keeps the render at 40 MP or below; pages that would need under
   72 DPI are refused.
2. **The sandbox turns "crash" and "hang" into ordinary rejections.** Neither PDFium nor Pillow
   crashed on this corpus, so the crash and hang paths were proven with test hooks.
3. **Three pages that look hostile were processed correctly and sent to retake,** not
   rejected: the image bomb (a black image covering the text: the text-layer check saw no
   visible words and OCR'd the page), the 1-million-operation page and the blank 3000 pt page.

## Limits

- No real-world malicious PDFs (exploit samples): the corpus tests resource exhaustion and
  malformed structure, not memory-corruption exploits. The sandbox limits their reach (separate
  process, memory cap) but is not a security boundary like seccomp or a separate container.
- The memory limit works on Linux only; on Windows, the time limit and size guard apply.
- OCR of a large legal page (40 MP) costs 33 s and about 900 MB in the worker: allowed, but the
  slowest case.
