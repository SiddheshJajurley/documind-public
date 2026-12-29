# ADR-0038: Every page of a PDF is read, and a file can hold several documents

- **Status:** Accepted (your decision, 2026-10-27: "apply the multi-page guard (6.0) now, then
  start 6.1")
- **Date:** 2026-10-27

## Context

DocuMind read only page 1 of a PDF. Test while preparing Phase 6: one PDF with two invoices was
**accepted** with the first invoice only; the second (INV-2024-6966, 5,964.35) was silently
dropped. A long invoice had its total on a page that was never read.

## Decision

1. **Stage 6.0 (same day, now superseded):** a PDF with more than one page went to review
   (`pages_not_read`).
2. **Stage 6.1:** every page is read (up to `MAX_PAGES = 20`; beyond: `pages_not_read`, review),
   each through the same sandbox, size guard, text-layer check and OCR as before.
3. **Segmentation** (`pipeline/pages.py`), from each page's own signals: "Page k of n", a different
   document number, a title with the same number (a repeated header), a title without a number
   (`document_boundary_uncertain`, review). Never a silent guess.
4. A document of several pages is **stacked** into one tall page (one resolution, text pages at
   200 DPI, scans scaled to match), so extraction, rules, the text-layer cross-check and the review
   page work on it unchanged. The item reader skips repeated table headers and "Page k of n"
   lines.
5. **Several documents in a file:** each is its own extraction (`part`, `parts`, `page_from`,
   `page_to`; migration 0004, unique per document, settings and part). The job writes parts 1..n
   beside part 0; a re-run overwrites them. `process_all` returns every document; `process_bytes`
   (one result) marks a file with more documents `more_documents_in_file` (review), so no caller can
   drop one silently.
6. **Schemas 1.1.0:** optional `source.page_from/page_to/part/parts`, reading path `mixed` (a minor
   version under ADR-0013). The 1.0.0 snapshots are kept in `var/schemas-1.0.0/`.

## Consequences

- **E30** (41 generated files, 75 documents: long invoices with and without page markers, batches of
  2-4 documents, scanned versions): 41/41 split exactly, 508/508 fields right, 0 wrong, 0 accepted
  with a wrong field, 74/75 item lists verified. Live: a 4-page batch became 3 extractions, each
  accepted, the 2-page one shown stacked in the review page with links to the other two.
- **Limits:** our generators repeat headers and markers in the way the rules expect; real files will
  vary (a missing number on a continuation page with a new title is the uncertain case). Two copies
  of the same invoice in one file are merged (same number) and then fail their arithmetic: review,
  not acceptance. Very long files cost OCR time per page (about 15-30 s per scanned page).
