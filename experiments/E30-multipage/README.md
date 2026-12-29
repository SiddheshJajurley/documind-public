# E30: every page, and splitting multi-document PDFs

**Question.** Stage 6.1 reads every page and decides where documents begin
([docs/PHASE6_DESIGN.md](../../docs/PHASE6_DESIGN.md), ADR-0038). Does it split files correctly, get
the fields of each document right, and never accept a document stitched from two, or half of one?

**Setup** (2026-10-27): 41 files from `synth.multipage`, the full default pipeline (text-layer
check, OCR for scans, LLM off), DMY dates. Reproduce: `python experiments/E30-multipage/run.py`.

## Results

| Files | Count | Split exactly right | Documents | Fields right / wrong / missed | Accepted | **Accepted wrong** | Items verified |
|---|---|---|---|---|---|---|---|
| Long invoices, page markers, repeated header (2-3 pages) | 10 | 10 | 10 | 70 / 0 / 0 | 10 | **0** | 10 |
| Long invoices, no markers, items only on later pages | 8 | 8 | 8 | 56 / 0 / 0 | 8 | **0** | 8 |
| Batches of 2-4 documents (invoices, receipts, 2-page invoices) | 10 | 10 | 34 | 228 / 0 / 0 | 34 | **0** | 34 |
| Scanned long invoices, markers | 4 | 4 | 4 | 28 / 0 / 0 | 0 | **0** | 4 |
| Scanned long invoices, no markers | 4 | 4 | 4 | 28 / 0 / 0 | 0 | **0** | 3 |
| Scanned batches | 5 | 5 | 15 | 98 / 0 / 0 | 0 | **0** | 15 |
| **All** | **41** | **41** | **75** | **508 / 0 / 0** | **52** | **0** | **74** |

- No result covered pages that were not exactly one real document.
- Scanned documents are not accepted: OCR'd document numbers always go to review (ADR-0026).
- Time: about 1 s per text page, 60-80 s per 2-3-page scanned file.

**Found and fixed on the way:** a repeated table header on page 2 ("Description Qty Unit price
Amount") was read as an item row without an amount, so the items of every long invoice could not be
checked. The item reader now skips header lines and "Page k of n" lines.

## Limits

- Our generators print headers, numbers and markers the way the segmentation rules expect. Real
  files will vary; the uncertain cases (a new title without a number) are covered by unit tests
  only, no generated file produced one.
- No duplicate pages, rotated pages, blank separator sheets, or mixed paper sizes yet.
