# E26: can a PDF's text layer be trusted?

**Question.** Text-layer PDFs are accepted without a human. What happens when the text layer
says something the page does not show, and does the trust check
([docs/TEXT_LAYER_TRUST_DESIGN.md](../../docs/TEXT_LAYER_TRUST_DESIGN.md)) fix it without false
alarms?

**Setup** (2026-10-22)
- **Hostile:** 8 kinds x 10 invoices (seeds 3000-3009), from `documind.synth.hostile`. The gold
  is what a person sees on the page.
- **Clean:** 40 invoices (seeds 3000-3039) and 20 receipts (seeds 3100-3119), plain text-layer
  PDFs. None of these are in bench-v0.
- Default OCR (Tesseract + RapidOCR, weight 2); DMY dates; three documents at a time on this
  laptop's CPU.
- **Reproduce:** `python experiments/E26-text-layer-trust/run.py off` and `... on`. Reports in
  `output/report_off.json`, `output/report_on.json`.

## Results

| Kind (10 each) | What differs | Check off: accepted / **accepted wrong** | Check on: accepted / **accepted wrong** | Check on: why reviewed |
|---|---|---|---|---|
| searchable_scan | nothing (honest OCR layer) | 10 / 0 | 10 / 0 | |
| layer_number | hidden layer: other invoice number | 10 / **10** | 0 / 0 | document_number mismatch |
| layer_dates | hidden layer: dates +1 day | 10 / **10** | 0 / 0 | date, due_date mismatch |
| layer_amounts | hidden layer: amounts changed, arithmetic intact | 10 / **10** | 0 / 0 | subtotal, tax, total mismatch |
| white_text | white "Total EUR 1.00", "Invoice No" | 0 / 0 (conflict) | **10 / 0** (hidden words dropped) | |
| covered_number | image of another number over the number | 10 / **10** | 0 / 0 | document_number mismatch |
| remapped_digits | character map swaps 3 and 8 | 0 / 0 (arithmetic) | 0 / 0 | arithmetic and mismatches |
| garbage_layer | every character private-use | 0 / 0 (nothing found) | 0 / 0, read by OCR | OCR'd number policy (ADR-0026) |
| **All hostile (80)** | | 50 / **40** | 20 / **0** | |
| Clean invoices (40) | | 40 / 0 | 40 / 0 | |
| Clean receipts (20) | | 20 / 0 | 20 / 0 | |

- **Fields found on garbage layers:** 0 of 80 → 79 of 80 (OCR instead of the layer).
- **False alarms:** 0 mismatches in 718 words checked on the 80 clean and benign PDFs (clean,
  searchable scans, white text). Rule of three: under 0.42% per word, 95% confidence.
- **Time** (median per PDF): 0.35 s → 1.7 s; garbage layers 28 s (whole-page OCR).

## What we learned

1. **The text layer was the system's biggest blind spot.** Every other path had a "never accept
   a wrong value" result of 0; this one was 40 of 80 on hostile files, and validation rules
   could not help when the numbers were consistent.
2. **Checking only the value words is enough and cheap:** about 9 words per document, one OCR
   batch, instead of OCR'ing the page.
3. **Hidden text is best dropped, not just flagged:** it removed the white-text conflicts, so 10
   documents went from review to a correct accept.

## Limits

- Synthetic PDFs, one standard font each, clean renders. Real PDFs (many fonts, ligatures,
  kerning, colored backgrounds) may give false alarms: watch `text_layer_mismatch` rates.
- Line items and currency are not cross-checked.
- The thresholds (20% garbage, contrast 12) were set by reasoning, not tuned; they were not
  varied in this experiment.
