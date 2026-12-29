# Design: checking OCR'd document numbers and supplier names

**Status:** built and proven, see [ADR-0064](adr/0064-ocr-identifier-check-and-supplier-memory.md)
(2026-11-11). Two changes from this design: numbers are remembered per document type, and the
memory is read from the confirmed extractions rather than a new `suppliers` table. Originally a
design awaiting your go-ahead (2026-11-10). It follows ADR-0063 and replaces ADR-0026's
"always review" with a check, where the data prove one.

## A correction first

ADR-0063 says FATURA invoices are blocked only by the document-number rule. That is wrong. In
the cached train outputs, **3 of 193** OCR'd invoices have the number as their only review
reason:

| Set (invoice pages read by OCR) | Pages | Also blocked by |
|---|---|---|
| Synthetic scans (E15) | 60 | **the supplier name: 39 have nothing else** |
| bench-v1 dev scans | 48 | the supplier name; reference numbers (`order_reference`, `original_invoice_number`) |
| FATURA train | 85 | arithmetic (48), date rules (30), supplier name (40), line items (29) |

So the number check alone unlocks almost nothing. **The number and the supplier name together**
are what stand between OCR'd invoices and acceptance, on the scans. FATURA has its own
arithmetic and date failures, a separate problem (see "Not in this design").

## What the data say (document numbers, `var/numcheck/`, train and dev data only)

There are 330 OCR'd document numbers with a value, and 7 are wrong.

| The wrong ones | How | What would catch it |
|---|---|---|
| `INV-2026-58457` (ADR-0026's own case), `CN-2023-7068`, `ON-2026-9652`, `ON-2026-`, `0034-561` | A character misread | **The second engine read it differently** (RapidOCR, ADR-0028) |
| `600` | A wrong line: an amount taken as the number | The second engine disagreed too |
| `90.31` | A wrong line: an amount | **The value is shaped like an amount** |

- **The strict rule:** every Tesseract view agrees, and RapidOCR read exactly the same string.
- **Result:** 253 of 330 numbers pass it, with **0 wrong**: 132 on invoices, 93 on receipts and
  28 on other pages.
- **Why ADR-0026 had no such check:** the second engine did not exist yet. Its original case,
  `58457`, is now caught by it.

**Supplier names** fail differently. On invoices, 82 pass the same strict rule and 5 of those
are wrong, all from FATURA: a person's name or an address chosen as the supplier ("Rhonda Cruz"
instead of "Morton-Leach"). Both engines read that line correctly; it was simply the wrong line.
A second reader cannot catch this. **A memory of known suppliers can**: "Rhonda Cruz" has never
been a confirmed supplier.

## The design

### Part 1: the number check (document number, order reference, original invoice number)

An identifier read by OCR loses `ocr_document_number_unchecked` when all of these hold:
1. **Two readers agree exactly:** every OCR view, and RapidOCR, on every word of the value.
2. **It is shaped like an identifier:** it has a digit, and it does not parse as an amount or a
   date. These are DocuMind's existing parsers, not a word list.
3. **It is not a duplicate:** the same supplier with the same number already in the database
   gives `possible_duplicate` (review). That is the costly error ADR-0026 was worried about.

It holds only in a domain where it is **proven**. As in ADR-0062: the 95% upper bound of the
error among numbers that pass is at most 0.5%. That needs **598 passing numbers with 0 wrong**
(947 if one is wrong). Today `invoice_ocr` has 132, so it is not proven yet. The data plan is
below. Receipts stay under the old rule regardless: their fields are reviewed anyway (ADR-0062).

### Part 2: supplier memory (option C of ADR-0026)

- **What it stores:** a new table `suppliers`. Each row holds a supplier name as a person
  confirmed it (an approved review, or a text-layer page), how often it was seen, and the
  shapes of its document numbers (`INV-9999-9999`).
- **What it learns from:** only confirmed documents, never unreviewed OCR.
- **The check:** an OCR'd supplier name that passes the strict rule and **exactly matches** a
  remembered supplier, after normalising case, spaces and punctuation, counts as
  confirmed (`confirmed_by: R-SUP-001`). That clears its `uncertain_ocr` and
  `low_field_confidence`: a person has already confirmed that exact name.
- **No match** (a new supplier, a misread, or a wrong line): review, as today. So a
  supplier's first invoice is always reviewed, and later ones can pass.
- **The number's shape:** when a remembered supplier has 5 or more confirmed numbers and all
  share one shape, a new number of another shape goes to review (`number_shape_unusual`). With
  fewer, or with mixed shapes, nothing is checked. The FATURA suppliers use 2 to 4 random
  formats each, so this rarely fires there. That is fine, because the rule only blocks.
- **Where the memory lives:** the database (API and worker), and an in-memory store for
  benchmarks and the CLI. **The harness** processes each supplier's documents in a fixed order
  and "confirms" each reviewed one from its gold, as a reviewer would.

### How it is proven (no test split is touched)

- **More train data**, logged and resumable as in ADR-0062:
  - 16 more FATURA **train** invoices per template (480; disjoint from the 120 already read);
  - 200 new synthetic scans (new seeds).
  - This should give about 600 or more passing invoice numbers. About 6–8 hours of OCR. The
    calibration cache grows with it, so ADR-0062 can be refit on the same rows later.
- **Supplier memory:** FATURA train in template order (one template is one supplier,
  20 invoices each), and the bench-v1 dev scans. It reports how many right names it confirms and
  how many wrong names it lets through (the target is 0).
- **Then the dev checks:** bench-real dev (FATURA dev templates, never seen), bench-v1 dev and
  bench-wild dev, against today's baselines. Any accepted wrong field stops the change.

## Expected effect, honestly

- **Synthetic scans:** most (about 40 of 60) have only the supplier name and the number left.
  With a known supplier and a proven number check they could be accepted.
- **FATURA:** little, until its arithmetic and date-rule failures are understood.
- **Real use:** each supplier's first invoice is reviewed; acceptance grows as suppliers repeat,
  which is how invoices arrive in practice.
- **If the 598 rows do not show 0 wrong, the number check stays off.** The memory and the
  duplicate check still help, and the result is reported as it comes.

## Not in this design (follow-ups)

- **Why FATURA fails R-ARITH-002 and R-DATE-002** on 48 and 30 of 85 train pages, while its
  dates score 1.0. Is it the data (discounts, shipping, due date before date), or the rules?
- **Receipts:** these need a receipt confidence bar first (ADR-0062).
