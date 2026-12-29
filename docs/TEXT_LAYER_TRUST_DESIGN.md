# Text-layer trust check (Stage 2.3)

**Status:** built and measured (experiment E26, ADR-0029), 2026-10-22.

## The problem, in one sentence

A PDF has two things that can disagree: the **text layer** (what a program reads) and the
**rendered page** (what a person sees). DocuMind used to trust the text layer completely, and
text-layer PDFs are the *only* documents it accepts without a human.

When do they disagree?

| Case | How it happens | Example |
|---|---|---|
| A scanner's OCR layer | "Searchable PDF" scanners put invisible OCR text over the scan image. OCR makes mistakes. | The page shows INV-2025-5037; the hidden layer says 5038 |
| Hidden text | Invisible (render mode 3) or white text. Accidental (templates) or deliberate. | A white "Total EUR 1.00" nobody can see |
| An image over text | A value is pasted over the original as a picture; the old text is still in the layer. | The page shows a new invoice number; the layer has the old one |
| A broken character map | The font maps the drawn glyphs to other characters (or to nothing usable). | The page shows "3", copy-paste gives "8" |

**Measured before the fix (E26, check off): 40 of 80 hostile PDFs were accepted with a wrong
field**: every hidden-OCR-layer case (wrong number, dates, and amounts changed so that the
arithmetic still adds up) and every covered-number case. The rules cannot see this: the numbers
are consistent; they are just not the numbers on the page.

## The design: three checks, cheapest first

```
PDF ── text layer has ≥ 3 words? ──no──► OCR it like a scan
            │ yes
            ▼
   1. garbage?  (> 20% of words are private-use / unassigned / control characters)
            │ yes ──► don't use the layer: OCR it like a scan
            ▼ no
   2. hidden words?  (no ink under the word's box on the rendered page)
            │ drop them: a person can't see them, so they are not on the document
            ▼
   extract fields from the visible words, as before
            ▼
   3. cross-check: crop every *value word* of 8 fields from the rendered page and OCR it
            │ any field whose words no engine reads as the layer says
            ▼
   that field → review, reason `text_layer_mismatch`
```

**1. Garbage** (`pdf/trust.py: garbage_fraction`). A word is garbage if it has a private-use,
unassigned, control or replacement character, or a "(cid:" leftover. That is what a font with
no usable character map produces. Above 20% the layer is ignored and the page is read by OCR.

**2. Hidden words** (`visible`). The page is already rendered (200 DPI, for the review page).
For each word: the standard deviation of the gray levels in its box. Printed text has strokes
(high variation); a blank area has none. Below 12 gray levels, nothing is drawn there, so the
word is invisible, white or covered by a white box, and is dropped. An invisible OCR layer over
a scan *is* over ink (the scan image), so it is kept and goes to check 3.

**3. Cross-check** (`crops_for`, `cross_check`). For supplier name, document number, date, due
date, subtotal, tax, total and amount paid: each word the value came from is cropped (4 px
margin) and read by Tesseract as a single line. Compared on letters and digits only, upper case
(so "1,234.56" vs "1.234.56" is not a mismatch). Where Tesseract does not confirm it, RapidOCR
reads it too; a word is a mismatch only if **no** engine reads what the layer says.

- **Why only the values?** They are what is accepted. About 12 words per document, one batch:
  1-2 s, instead of OCR'ing the whole page (about 15 s).
- **Why review and not "use the OCR reading"?** When the two disagree, we do not know which is
  right without a person. Review is the safe choice; the review page shows both.
- **No OCR available?** The document goes to review with `text_layer_unverified`. A text layer
  is never accepted unchecked.

## Output

`source.text_layer_check` in every PDF's JSON:

```json
{"garbage_fraction": 0.0, "hidden_words": 6, "used": true, "verified": true,
 "words_checked": 12, "mismatches": [{"field": "document_number",
 "text_layer": "INV-2025-5087", "ocr": ["INV-2025-5037", "INV-2025-5037"]}]}
```

The check's version is part of the settings hash, so PDFs stored before it are read again.

## Results (E26)

80 hostile PDFs (8 kinds x 10) and 60 clean PDFs (40 invoices, 20 receipts):

| | Check off | **Check on** |
|---|---|---|
| Hostile: accepted with a wrong field | **40 of 80** | **0 of 80** |
| Hidden white text (10) | review (field conflict) | accepted, all fields right |
| Garbage layer (10) | review, 0 fields found | read by OCR: 79 of 80 fields right |
| Honest searchable scans (10) | accepted | accepted |
| Clean PDFs accepted | 60 of 60 | 60 of 60 |
| False alarms (words checked on clean and benign PDFs) | n/a | **0 of 718** (95% upper bound 0.42% per word) |
| Median seconds per text-layer PDF | 0.35 | 1.7 |

Details: `experiments/E26-text-layer-trust/README.md`.

## Limits

- **Synthetic only**, one font family per document, clean renders. Real PDFs have more fonts,
  ligatures and kerning; the false-alarm rate must be watched on real files.
- **Line items are not cross-checked**, only the 8 header fields. A tampered item row still has
  to add up to a checked subtotal, so it cannot change an accepted total, but its own values are
  not verified.
- **Currency is not cross-checked** (single symbols crop and OCR poorly).
- **Only page 1** is read, as everywhere in DocuMind for now.
- Text in light gray on white, or on a dark background, relies on the contrast threshold (12).
