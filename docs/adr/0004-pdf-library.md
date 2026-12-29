# ADR-0004: pypdfium2 for PDF inspection, text and rendering; PyMuPDF excluded

- **Status:** Accepted on 2026-10-21 (decision M-3 approved)
- **Date:** 2026-10-21

## Context

We need four things from a PDF library: page count and metadata, character or word boxes from the
text layer, rendering pages to images, and robustness against malformed files. The project is
meant to be a public portfolio piece, and possibly more later (ADR-0019).

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **pypdfium2** 5.14.0 | Apache-2.0 or BSD-3; PDFium BSD-style [PDF-2] | Character boxes (`get_charbox`), bounded text, fast rendering to PIL or NumPy; Windows and Linux wheels; Docling uses it too [LAY-1] | We group characters into words and lines ourselves. That is a small, testable task, and educational. |
| PyMuPDF 2.0 | **AGPL-3.0 or a paid Artifex license** [PDF-1] | Word and character boxes; rendering; mature | Artifex states that AGPL use inside a server-based service requires releasing the whole application under the AGPL; otherwise a commercial license is needed [PDF-1]. That constrains DocuMind's own license. |
| pdfplumber 0.11.10 + pdfminer.six | MIT [PDF-3] | Word boxes and table strategies out of the box | Pure Python and slower (not measured here); rendering goes through pypdfium2 anyway (inferred from its dependency) |
| pypdf 6.21.1 | BSD-3 [PDF-5] | Pure Python | The docs warn coordinates "may be wrong" for complicated documents; no rendering; several 2026 advisories for loops and memory use |

## Decision

- pypdfium2 for inspection, the text layer and rendering, behind a small `pdf` module interface.
- pikepdf (MPL-2.0) is an optional repair step for malformed files, used only if the Phase 2
  hostile-file corpus shows it is needed [PDF-4].
- pdfplumber is allowed as a dev-only comparison tool for word grouping.
- PyMuPDF is excluded from the default install.

## Rationale

- pypdfium2 does everything we need under a permissive license.
- Excluding PyMuPDF keeps DocuMind's license choice open.

## Consequences

- We write and test character → word → line grouping, with fixtures covering ligatures, rotated
  text and tight kerning.
- Rendering runs in the sandboxed subprocess (proposal E.9), because PDFium is native code.

## Verified facts relied on

PDF-1, PDF-2, PDF-3, PDF-4, PDF-5, LAY-1.

## Reconsider when

- You choose AGPL-3.0 for DocuMind (decision M-2). PyMuPDF is then a legitimate option.
- Or pypdfium2 measurably fails on a class of real PDFs that PyMuPDF handles (keep failing files
  as fixtures).

## Validating experiment

Phase 1.2: golden tests on generated PDFs (text-only, image-only, mixed, `/Rotate`-d pages,
Type 3 fonts), plus a hostile-file corpus. Compare word boxes from our grouping with pdfplumber's
on 10 digital invoices: they should agree on ≥ 99% of words.
