# ADR-0026: Document numbers read by OCR always go to review, until a per-supplier check exists

- **Status:** Accepted (your decision, 2026-10-22)
- **Date:** 2026-10-22

## Context

Money is checked by arithmetic, and dates by range and payment terms. A document number has no
rule: nothing on the page says what it should be.

- **What the first bench-v0 dev baseline found:** on scan inv-scan-1005, every OCR view read
  "INV-2026-5857" as "INV-2026-58457", at agreement 1.0. The document was accepted with the
  wrong number.
- **Why no current signal can catch it:** requiring every view to agree
  (`min_agreement_unconfirmable`) already caught a misread supplier name, but views that agree
  on a wrong reading pass that bar.
- **Why it matters:** a document number is used for duplicate detection and payment matching,
  so a wrong one is costly.

## Alternatives

| Option | Effect |
|---|---|
| **A. Always review a document number read by OCR (scans and photos)** | No OCR'd number is accepted unchecked; scans and photos lose automatic acceptance |
| B. Keep the all-views-agree bar and record the risk | More acceptance; the observed silent error stays possible |
| C. A per-supplier check: each supplier's number format and sequence learned from past documents | The real fix, but it needs stored history (database, Phase 1.6 and later) |

## Decision

**Option A, until option C exists.**

- **Setting:** `ExtractionSettings.review_ocr_document_number`, True by default.
- **Applies to:** any document number whose value evidence came from OCR. It adds the review
  reason `ocr_document_number_unchecked`.
- **Text-layer PDFs are not affected:** their text is exact.

## Consequences

- **Scans and photos are no longer accepted automatically** whenever a document number is
  printed, which is nearly always. Every such document goes to a person. When the number is the
  only reason, the reviewer confirms one value, not every field.
- **The bench-v0 dev baseline is re-run with this policy.** The outcome is in
  `docs/PHASE1_COMPLETION_DESIGN.md`.
- **Revisit when option C is built.** A per-supplier format and sequence check is the planned
  way to lift this. It needs the document history that stage 1.6 (database) starts to keep.
