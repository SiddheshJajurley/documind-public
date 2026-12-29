# E05: the evidence linker's oracle test

**Question.** Stage 3.3's linker (`extraction/linker.py`) answers "where on the page is this
value?". Anything that proposes a value without a box (the LLM of Stage 3.4, a correction) relies
on it, and **a value it cannot find is never accepted**. Given the *correct* values, does it find
them, in the right place, and does it refuse slightly wrong ones?

**Setup** (2026-10-26)
- **Text layer:** 40 invoices (seeds 3000-3039) and 20 receipts (3100-3119), 620 gold values.
- **OCR:** the default OCR setup's cached words for 60 damaged invoice scans, 64 receipt photos
  and the 40 OCR'd bench-v0 dev documents, 984 gold values.
- **Perturbed values:** each amount +0.01, each date +1 day, each document number with its last
  digit +1: 1,340 values that are *not* on the page.
- **Reproduce:** `python experiments/E05-grounding/run.py`. Report: `output/report.json`.

## Results (after the two fixes below)

| | Text layer | OCR'd pages |
|---|---|---|
| Gold values located (recall) | **620 / 620 (100%)** | **962 / 984 (97.8%)** |
| Same place as the rules' evidence, where the rules were right | **100%** | **100%** |
| Perturbed values "located" | **0 / 480** | **0 / 860** |

The 22 misses on OCR'd pages are OCR damage (a supplier name or a date not read correctly), not
the linker: the value is not in the words.

## Bugs found and fixed

1. **`parse_amount` crashed on OCR-split numbers.** "2, 30", "4, 4", "6. 89" (one number read as
   two words) raised `InvalidOperation` instead of returning "not an amount". The pipeline could
   hit the same input. Fixed, with tests (`test_malformed_or_ocr_damaged_text_is_not_an_amount`).
2. **A near miss hid the exact name.** "Northwind Paper" (two letters short: `partial`) caused the
   span "Northwind Paper Co" (exact: `located`) to be dropped as "a longer span around a shorter
   match". Text-layer supplier recall was 63/80; now 80/80. A longer span is now dropped only
   when the shorter match is at least as good (`test_a_near_miss_inside_the_name_does_not_hide_the_exact_name`).

## Limits

- Synthetic documents; values on one text line (a name split over two lines is not joined).
- Dates match any valid reading (03/06 matches 3 June and 6 March): choosing the order is the
  extractor's job.
