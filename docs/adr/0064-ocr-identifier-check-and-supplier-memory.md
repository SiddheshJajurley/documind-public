# ADR-0064: A proven two-reader check for OCR'd identifiers, and a supplier memory

- **Status:** Accepted
- **Date:** 2026-11-11
- **Design:** [OCR_IDENTIFIERS_DESIGN.md](../OCR_IDENTIFIERS_DESIGN.md)

## Context

ADR-0026 sent every document number read by OCR to review (`ocr_document_number_unchecked`):
in bench-v0 dev every Tesseract view read "INV-2026-5857" as "INV-2026-58457". It named two
later options: a check that could catch such misreads, and (option C) a memory of what people
had confirmed per supplier.

ADR-0063 showed what still blocks scanned invoices. In the cached train outputs the document
number is the *only* reason on 3 of 193 OCR'd invoices; on the synthetic scans, 39 of 60 have
just the number and the supplier name left. So the two fields together are the blocker.

Since ADR-0026, a second OCR engine votes (RapidOCR, ADR-0028/0061). It reads differently from
Tesseract, so when both read exactly the same string, a misread must happen twice, the same way.

## Alternatives

| Option | For | Against |
|---|---|---|
| Keep ADR-0026 (always review) | Safe | Every scanned invoice is reviewed, forever |
| A per-supplier format list (regexes) | Simple | Hand-written; the user asked that nothing be hardcoded |
| **Two readers agree + identifier-shaped, proven per domain** | Learned from data; uses an independent reader; only lifts where the data prove it | Needs ~600 labelled numbers per domain; costs hours of OCR |
| A model (tagger) confidence alone | Already exists | Its bar is per field, not about character misreads |

For supplier names a second reader does not help: the wrong ones were the *wrong line* (a
buyer's name, an address), read perfectly by both engines. Only knowing the supplier helps.

## Decision

1. **Number check** (`extraction/identifiers.py`). An OCR'd `document_number`,
   `original_invoice_number` or `order_reference` loses `ocr_document_number_unchecked` when every
   Tesseract view agrees and RapidOCR read the same string on every word of the value, and the
   value has a digit and parses as neither an amount nor a date. Only in a domain the data prove
   (`lexicon/identifier_check.json`, written by `scripts/build_number_check.py`): the 95%
   Clopper–Pearson upper bound of the error among passing numbers at most 0.5% (ADR-0037's
   target). Receipts are never proven here; their fields are reviewed anyway (ADR-0062).
2. **Supplier memory** (`suppliers.py`), learned only from confirmed documents (an approved
   review with its corrections, or an accepted text layer), never from unreviewed OCR:
   - **R-SUP-001:** an OCR'd supplier name that both readers agree on and that matches a
     confirmed supplier (ignoring case, spacing and punctuation) is confirmed; its
     `uncertain_ocr` and `low_field_confidence` are lifted;
   - **`possible_duplicate`:** the same supplier and number were already confirmed;
   - **`number_shape_unusual`:** 5 or more confirmed numbers of one shape, and this one differs.
   - Numbers are kept **per document type**: invoices and credit notes are separate series.
   - The worker builds it from the database (`storage/db.supplier_memory`); the harness and CLI
     use an in-memory store (`--supplier-memory`), confirming each reviewed document from gold.

## Rationale

**The proof** (`var/numcheck/report.json`; train and dev data only, never a test split). The
first batch of extra FATURA train invoices gave 481 passing numbers (bound 0.62%, not proven).
A second batch of 300 (10 more per template, disjoint) was read and the proof run again:

| Domain | OCR'd numbers | Wrong | Pass the check | Wrong among passing | 95% bound | Proven |
|---|---|---|---|---|---|---|
| invoice_ocr | 783 | 11 | 623 | **0** | **0.48%** | **yes** |
| other_ocr | 218 | 3 | 177 | 0 | 1.68% | no |
| receipt_ocr | 84 | 1 | 69 | 0 | 4.25% | never (by design) |

All 15 wrong numbers in the data fail the check. 12 because the readers differ: character
misreads ("S" for "5" in "9YS5M9d-882", "INW" for "INV") and wrong lines ("600"). 3 because they
are amounts taken from the wrong line ("65.76", "16.60", "1.00"), which **both readers agreed on**,
so the shape test is what stops them. ADR-0026's own case ("58457") is caught by RapidOCR.

**Supplier memory replay** (FATURA train, one template = one supplier, instance order, 900
invoices): 406 names lifted, **all 406 right**; all 155 wrong names stayed in review (a name
never confirmed cannot be lifted). 0 false duplicates.

**Dev checks** (one run each with `--supplier-memory`, compared with the ADR-0062 baselines):

| Set | Accepted | Accepted wrong | Micro F1 |
|---|---|---|---|
| bench-v1 dev | 105 → **109** | **0** | 0.939 → 0.952 |
| bench-real dev | 0 → 0 | 0 | 0.827 → 0.827 |
| bench-wild dev | 0 → 0 | 0 | 0.569 → 0.579 |

- bench-v1 dev's new accepts are 4 scans (2 invoices, 2 credit notes, one file holding two
  documents) whose number and supplier were the last reasons; each was checked against gold:
  no wrong field. (The baseline's 5 "rejected" were Tesseract timeouts while the laptop slept;
  they are reviewed now, as in their rerun.)
- The first run mixed a supplier's invoice and credit-note numbers, which sent one correct
  credit-note PDF to review as `number_shape_unusual` (108 accepted). Numbers are now kept per
  document type; bench-v1 dev was run again (`var/numcheck/dev/bench-v1-dev-kind.json`): 109.
- `ocr_document_number_unchecked` on bench-v1 dev: 68 → 47 documents;
  `supplier_name:low_field_confidence`: 68 → 27.
- bench-real and bench-wild do not move: FATURA's printed arithmetic and dates are random
  (ADR-0065) and receipts have no proven bar (ADR-0062).

## Consequences

- Scanned invoices from a known supplier, with a number both engines read identically, can now
  be accepted. Each supplier's **first** document is always reviewed.
- The worker reads the memory from PostgreSQL per job (one query over confirmed extractions).
  It grows with use; at large volumes it needs an index or a table of its own.
- `scripts/build_number_check.py prove` must be rerun when the OCR setup changes (its key is in
  the learned file, `ocr`), as with the calibration (ADR-0062).
- The FATURA train cache now has 3 batches (4 + 16 + 10 per template), so ADR-0062's calibrator
  can be refit on more invoice rows later.

## Follow-ups

- **The proof uses the cached features**, which cannot tell a word with no second-engine verdict
  (engine "") from one where it agreed. The code refuses those words, so the code passes a
  subset of what the proof counted; the bound holds for it.
- **other_ocr** (177 passing, 1.68%) needs about 420 more passing numbers to be proven.
- **The memory's duplicate check** has 0 fires on real data (no duplicates in FATURA); it is
  tested in unit and DB tests only.

## Reconsider when

- Any accepted OCR'd number is wrong in production review or a test split: the proof is wrong.
- The OCR engines or their weights change: rerun `build_number_check.py prove`.
- Suppliers that legitimately change number formats show up as `number_shape_unusual` often.

## Validating experiment

The bench-v1 and bench-real **test** splits, run once with the memory, after the next batch of
changes: any accepted document with a wrong number or supplier name disproves this ADR.
