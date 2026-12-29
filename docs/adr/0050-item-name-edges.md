# ADR-0050: Item names trimmed at their edges on learned evidence, and leading quantities

- **Status:** Accepted (your decision, 2026-11-02: "Yes: build docs/NAME_EDGES_DESIGN.md with
  leading quantities included and G and A fitted on bench-v1 dev photos plus bench-real dev.
  Measure, commit and push.")
- **Date:** 2026-11-03

## Context

After fix 3b (ADR-0049), 95 of 1,172 item names were still wrong on the synthetic receipt photos,
and 71 of the original 104 errors had extra or missing words: stray marks and pieces of other
columns at the edges ("| Dish soap", "Toothpaste 26 20.69"). On real CORD receipts only 6 of
142 names were right, mostly because the quantity starts the name ("1 TRUFFLE CREAM"). Real names
also use symbols and numbers at their edges ("[RICHE] WHITE", "PAKET DOSIRAK 3"), so trimming
needs evidence. Design: [NAME_EDGES_DESIGN.md](../NAME_EDGES_DESIGN.md).

## Decision

`src/documind/extraction/name_edges.py`. It runs on OCR rows only; a text layer is exact.
1. **Column gap.**
   - A name is split where two words are more than **G = 4.4** character widths apart.
   - The part kept is the one with the most letters, each letter weighted by its OCR agreement:
     a stray word only some views saw ("SERIES" beside "Eggs x12") weighs less.
2. **Edge marks.** A word with no letter or digit at the name's edge is dropped when either:
   - its OCR agreement is below **A = 0.713**, or
   - real names never use its symbol at that edge.
3. **Glued symbols.** A symbol glued to the name's first or last word ("�Pasta") is removed
   when real names never use it at that edge. This runs *after* word correction: the "!" of
   "500m!" is an "l" to the corrector.
4. **Leading quantity.** A whole number of 1–2 digits before the name becomes the row's
   quantity (note `quantity_from_name`) when all of these hold:
   - the row has no quantity;
   - a word follows;
   - arithmetic allows it: the number is 1, or the number times the printed unit price gives
     the amount.

   "7 UP CAN" keeps its 7.
5. **What is learned** (`scripts/build_name_edges.py` writes `src/documind/lexicon/name_edges.json`):
   - **edge symbols**, from CORD **train** item names (3 or more uses): real names start with
     `( * + - = [` and end with `% ) * - . = ]`;
   - **G**: the largest gap between two words of a gold name on dev (3.4 character widths), plus
     one;
   - **A**: just below the lowest agreement of a mark that belongs to a gold name on dev (0.714).

   The dev data is the 25 bench-v1 dev receipt photos plus bench-real dev's 100 CORD receipts,
   whose OCR is cached and resumable.
6. Evidence keeps every word. A word left out gets role "other"; a leading quantity gets
   "quantity". Rows changed this way carry the note `name_trimmed`.

## Consequences

Measured:
- **Synthetic receipt photos (E25, never used to fit):** item names 1,077 → **1,139 of 1,172**
  right, 0 right→wrong. Three already-wrong names changed but stay wrong, for example
  "Butter 2509 3x246" → "Butter 2509".
- **bench-real dev:**
  - item names on rows matched by amount: 6 → **64 of 142** right;
  - field metrics unchanged, 0 accepted wrong.
  - On the cached words with both steps off and then on: 6 → 62 right, 0 right→wrong, and
    46 quantities taken from the name, **all 46 equal to the gold quantity**.
- **Synthetic text-layer snapshot (150 documents):** unchanged.
- **Tests:** 558 passed.
- What is left on the synthetic photos: misread units ("Cheddar 2009" for "200g", "Rice lkg") and
  a lone trailing "-". A trailing "-" is kept: real names end with "-", and its agreement is
  above A.

## Reconsider when

- More real receipts with item gold are available: refit G and A.
- A new OCR setup: rerun `scripts/build_name_edges.py`, after deleting
  `name_edges_cord_dev.json` to redo the OCR.

## Validating experiment

- Set G to 2.4, the bench-v1-only fit. Real CORD names with wide spacing should then be cut,
  and right→wrong on CORD dev should rise above 0.
