# Design: understanding item names instead of hard-coding fixes

**Status:** built (fix 3b, ADR-0049, 2026-11-02): item names only, with a margin fitted on
bench-real dev. Supplier names are left out: correcting them pulled right surnames to dictionary
words. Your direction: "don't hardcode these values but make sure the system understands it
properly." It replaces the three regex patterns tried for "500m!" → "500ml", which were removed
before any commit.

## The idea: pick the reading that makes sense, from evidence we learn

OCR gives more than one answer. Every word in DocuMind already comes from several reads: views of
the image through Tesseract, plus RapidOCR. They are stored as `readings` on each consensus word.
For "500ml" one read may say "500m!" and another "500ml". Today the vote picks a reading by
agreement only. The system should also ask **which reading is a plausible word**.

This is the classic *noisy channel* method:

> best word = the candidate *w* that maximises P(what OCR saw | *w*) × P(*w*)

- **P(what OCR saw | *w*): a confusion model, learned, not written.**
  - We align OCR output with the true text on documents whose truth we know: our synthetic scans
    and photos, rendered through every degradation we have.
  - Counting gives the probability of each character change: "l" read as "!", "1" read as "l",
    "g" read as "9", a dropped letter...
  - It describes the OCR's eyes, not the words, so learning it from synthetic data does not leak
    the test vocabulary.
  - It is relearned with one command when the OCR setup changes, like the calibrator.
- **P(*w*): a vocabulary, learned, not written.**
  - Words and their frequencies from **training data only**: CORD's train split (real item names)
    and FATURA's training templates.
  - Plus an open word list for general English, SCOWL or similar, permissive licence, checked
    before use.
  - The units and shapes ("500ml", "1kg", "x12") come from *shapes* seen in that data
    (`<number><letters>`), not from a list I type.
  - **Our own generators' item names are never put in the vocabulary.** Otherwise the synthetic
    measurement would only show that the system memorised them.

## The decision rule (safety first)

A word is changed only when all of these hold:
1. The better reading is **one the engines actually produced**, or is one character change away
   under the learned confusion model. No invented spellings.
2. Its probability beats the voted reading by a large margin (a threshold fitted on dev data), and
   it is in the vocabulary while the voted reading is not.
3. It is in an **item name or the supplier name**. Amounts, dates and numbers are never touched:
   they have their own parsers and the arithmetic.

What OCR read stays in the evidence. The name carries a note (`name_corrected`), so the review page
shows both.

## How it is measured, honestly

- **Real data:** CORD dev item names (bench-real gold has them), which the vocabulary never saw.
  Names right / wrong, **and how many right names became wrong (must be 0 or near 0).**
- **Synthetic photos and scans:** the 89 receipt photos used today (1,068 / 1,172 names right as
  the baseline). The vocabulary does not contain the generator's names, so this measures the
  confusion model plus general words, not memory.
- **bench-real dev:** field and item numbers must not drop; 0 accepted wrong.

## Where it fits

It becomes fix 3b, after fix 3 (labels mined from training data), because both read the same
training files. Effort: medium.
- A builder script for the confusion model and the vocabulary (`scripts/build_lexicon.py` → files
  in `src/documind/lexicon/`, like the calibrator's JSON).
- A small chooser in the consensus step, with tests.

## Decisions for you

1. **General word list:** add an open English word list (recommended: names like "yogurt" or
   "toothpaste" are not all in CORD), or train data only (narrower).
2. **Scope:** item names and supplier names (recommended), or item names only first.
