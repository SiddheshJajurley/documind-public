# E28: does the document-type router tell invoices, receipts and look-alikes apart?

**Question.** Stage 3.5 routes each document to `invoice`, `receipt`, `other` (a look-alike:
quotation, purchase order, credit note, delivery note, statement, pro forma invoice) or
`unknown` (`extraction/doctype.py`). Is it right, and is a look-alike ever processed as an
invoice?

**Setup** (2026-10-26)
- **Text layer (116):** bench-v0 dev's 20 text PDFs, 40 invoices (seeds 3000-3039), 20 receipts as
  PDFs (3100-3119), 36 look-alikes (6 kinds x 6 seeds, `synth.other_documents`: a synthetic
  invoice with its title and invoice-only wording changed).
- **OCR, cached (164):** the default OCR setup's words for 60 damaged invoice scans, 64 receipt
  photos and the 40 OCR'd bench-v0 dev documents.
- **OCR'd look-alikes (12):** 6 kinds x 2, as image-only scans through the full pipeline.
- **Reproduce:** `python experiments/E28-doctype/run.py`. Report: `output/report.json`.

## Results

| Set | Documents | Correct | Look-alike routed as invoice or receipt |
|---|---|---|---|
| Text layer | 116 | **116** | 0 of 36 |
| OCR (cached) | 164 | **164** | (none in the set) |
| OCR'd look-alikes | 12 | **12** | 0 of 12 |

Every look-alike, including "PRO FORMA INVOICE" (which contains the word *invoice* and an
"Invoice No"), came out `other` and went to review with `document_type_other:<title>`. Two of the
scanned look-alikes were asked for a retake (unreadable numbers) before the type mattered.

## Limits

- **Our own generators only.** The router keys on titles and wording our documents use; real
  documents will have titles and phrasings it does not know (they become `unknown`, so review,
  which is the safe direction).
- **Fixed after the first run:** a large title sharing a text line with other words (E06's unseen
  layout: "INVOICE" on the line of the supplier's name) was missed, so the invoice was `unknown`.
  Runs of large print in the header now count as titles; the run above is after the fix.
- No other languages.
