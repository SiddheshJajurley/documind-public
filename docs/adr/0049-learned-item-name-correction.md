# ADR-0049: Item names: a learned noisy-channel corrector, with a margin fitted on real receipts

- **Status:** Accepted. Your decisions, 2026-11-02:
  - "Build docs/WORD_UNDERSTANDING_DESIGN.md as fix 3b, with an open English word list (licence
    checked) and both item and supplier names."
  - "Fit the margin on bench-real dev so no correct word is changed there; keep only the
    confident fixes."
- **Date:** 2026-11-02

## Context

OCR reads "Olive oil 500ml" as "Olive oil 500m!". You asked that the system understand such
words, not have fixes typed in (the three regexes tried first were removed). The design is in
[WORD_UNDERSTANDING_DESIGN.md](../WORD_UNDERSTANDING_DESIGN.md).

## Decision

1. **Noisy channel** (`src/documind/extraction/names.py`).
   - The rule: best word = argmax P(what the OCR saw | word) × P(word).
   - Candidates are one character change away from the voted word, or a reading one of the engines
     produced (`Token.readings`). A candidate is scored against the closest of those readings.
   - "Keep the word as read" is also a candidate. Its probability is P(a name word is not in the
     vocabulary) × P(its letters).
2. **Learned files** (`scripts/build_names.py` writes `src/documind/lexicon/`).
   - `vocabulary.json`:
     - item-name words of CORD **train**;
     - SCOWL 2020.12.07 (words, capitalized words and abbreviations, levels 10–50, abbreviations
       up to 70), under a permissive licence; its notice ships as `SCOWL-COPYRIGHT`;
     - unit suffixes seen after a number in CORD train (`gr`, `ml`, `pcs`);
     - the unknown-word rate (43% of CORD item-name words are not English) and letter
       frequencies.
   - Our generators' item names are never read.
   - `confusion.json`: letter keep, swap, drop and add counts. They come from the 60 E15 scans
     and 80 new receipt photos (seeds 9000–9009), compared with their known text.
3. **Margin fitted on dev data.**
   - The data: the 25 bench-v1 dev photos, plus all 100 bench-real dev CORD receipts run
     through the pipeline at margin 0.
   - The margin is the smallest lead at which no right word there is made wrong: **9.76**.
4. **Scope.**
   - Corrected: item names, and only words read by OCR. A PDF text layer is exact.
   - Unchanged: amounts, dates and numbers.
   - Each corrected item carries `name_corrected`, and its evidence keeps what the OCR read.
   - A number followed by letters ("1L", "6x") counts as plausible and is left alone. A
     replacement must be a vocabulary word, or a number with a learned unit.
5. **Supplier names are not corrected.**
   - On bench-real dev, correctly read FATURA surnames were pulled to dictionary words ("Navarro"
     → "Navarre", "Duran" → "Quran", "Olson" → "Jolson"). Supplier F1 fell from 0.48 to 0.11.
   - Company names are mostly proper names, which the item-name model does not describe.
6. **The harness now scores item names on rows matched by amount** (`metrics.item_names`). It
   counts corrections, and how many changed a right name to a wrong one.

## Consequences

Measured:
- **Synthetic receipt photos (E25, 64 photos, never used to learn or fit):**
  - item names right: 1,068 → **1,077 of 1,172**, 0 right→wrong. All 9 fixes are "500m!" →
    "500ml".
  - supplier names unchanged (58/64).
- **bench-real dev:**
  - field metrics unchanged from ADR-0048, 0 accepted wrong;
  - item names on rows matched by amount: 6 of 142 right;
  - 1 correction ("jiant" → "giant", a right word), 0 right→wrong. The whole name still differs
    from the gold because of trailing pieces ("x1 Rp."), which is the next fix.
- **At margin 0** (the plain Bayes rule) there were 26 changes on CORD dev:
  - 8 fixes ("CREAN" → "CREAM", "PUTIR" → "PUTIH", "PARET" → "PAKET");
  - 14 harms to right Indonesian words ("Kolonel" → "Colonel", "TUTUP" → "TUTUG", "Bandeng" →
    "Banding");
  - 4 neutral.
  - Leads of fixes and harms overlap, so the strict margin keeps only strong evidence: a known unit
    one change away, or a word an engine read outright.
  - Some "harms" are spelling slips in CORD's own gold ("COFFE", "Kmbinasi"). They still count:
    that is the strict reading of "no correct word changed".
- **Most wrong item names are not misread words.** Of the 104 wrong names on the E25 photos,
  71 have extra or missing words: stray marks and leftover numbers at the name's edges. That is
  the next fix.
- The confusion data is thin: 35 misread words in 7,278 pairs. The OCR rarely misreads letters
  inside words on our documents.

## Reconsider when

- More real receipts with item-name gold are available: refit the margin.
- The OCR setup changes: rerun `scripts/build_names.py`. It deletes nothing; delete
  `names_photos.json` and `names_cord_dev.json` to redo the OCR.

## Validating experiment

- Set the margin to 0 and rerun the CORD dev log. It should again show 14 harms, as listed in
  `names_cord_dev.json`.
- Remove the engines' readings from the candidates. "SHARGE" → "CHARGE" on dev should then no
  longer pass.
