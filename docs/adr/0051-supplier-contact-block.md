# ADR-0051: Supplier name from the line above contact lines; titles and contact keys learned

- **Status:** Accepted (your decision, 2026-11-03: "start building it", fix 4 of
  docs/ACCURATE_LIGHT_DESIGN.md)
- **Date:** 2026-11-03

## Context

On bench-real dev the supplier name was the weakest field on invoices: 17 of 40 right (F1 0.48).
The header rule took the tallest text above the first label. On FATURA's layouts that was often a
page title ("COMMERCIAL"), a "Key: value" line ("Buyer :Russell King",
"Email:terri92@example.net") or the buyer's block. A typed list of titles and keys would only fit
the invoices we have seen. Your rule is that such words are learned from data.

## Decision

`find_supplier` in `src/documind/extraction/document_fields.py`:
1. **Learned words.** `scripts/build_supplier_lexicon.py` reads FATURA's **train** templates
   (never dev or test) and writes `src/documind/lexicon/supplier.json`. It keeps titles and
   contact keys that appear in at least 2 templates:
   - **titles:** commercial invoice, invoice, tax invoice;
   - **contact keys:** address, bill to, buyer, email, site, tel.
2. **What is never a name.** These lines are skipped anywhere in the header:
   - a line that is a title as a whole;
   - a "Key: value" line, a word followed by a colon in its first two words;
   - a line starting with a digit;
   - a line with fewer than two letters.
3. **Contact evidence.** A header line counts as a seller block's name when, within the next 3
   lines in its column, there is a contact line:
   - a learned key ("Email:");
   - an "@";
   - a web address;
   - a street number followed by a word.

   The first such line wins (note `contact_below`). Without contact evidence, the old rule
   applies: the tallest text before the first label, the topmost on a near tie.
4. Nothing can confirm a name, so a supplier name still always goes to review when OCR is in
   doubt.

The same change makes the evaluation harness sturdier:
- An OCR timeout on one file is recorded as `ocr_failed` (the document is rejected and its fields
  count as missed), and the run goes on.
- One progress line is printed per finished file: time, k/N, seconds, elapsed and time left.
- Gold can say `spaces_unreliable` for WildReceipt (ADR to follow with its baseline).

## Consequences

Measured on bench-real dev (150 documents):
- **Supplier name:** 17 → **25 of 40** right; F1 0.48 → **0.63**.
  - 8 fixed, all on title or key-value lines.
  - Nothing that was right became wrong.
- **Not fixed:**
  - FATURA template 10: the buyer's city line is picked.
  - Templates 18 and 48 (10 documents): a stylised logo is read as junk ("SIMPDEHY",
    "CAILLENTY") and picked because contact lines sit under it. Before this change 9 of those 10
    were missed; now they are wrong. Every one goes to review.
- **Everything else unchanged:** micro F1 0.818 → 0.826; 0 accepted and 0 accepted wrong in every
  group.
- **3 CORD receipts failed OCR:** Tesseract timed out after 900 s on a laptop at 100% CPU. They
  count as rejected, which explains the small drops in tax, total and item names. Outside those
  3, only supplier errors changed.
- **Run time:** 3.2 hours, against about 1 hour before, because of CPU contention and the three
  15-minute timeouts.
- **Synthetic text-layer snapshot (150):** supplier values unchanged; 40 outputs gain the note
  `contact_below`.
- **E25 photos:** supplier 58 → 59 of 64.

## Reconsider when

- A logo is read as letters: require a readable name, for example letters the name model knows
  or OCR agreement above the edge threshold A (ADR-0050), before contact evidence counts.
- More invoice layouts with gold are available: rebuild `supplier.json`.

## Validating experiment

Remove `contact_keys` from `supplier.json`. FATURA templates 06, 17 and 47 should lose their
fixes, and supplier should fall back towards 17 of 40.
