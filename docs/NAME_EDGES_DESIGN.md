# Design: clean item names at their edges (stray marks and leftover numbers)

**Status:** built (ADR-0050, 2026-11-03), leading quantities included; G = 4.4 and A = 0.713
fitted on bench-v1 dev photos and bench-real dev. Follows fix 3b (ADR-0049).

## The problem, measured

On the 64 synthetic receipt photos (E25), 104 of 1,172 item names are wrong after fix 3b's
corrections (95 remain wrong). **71 of the 104 have extra or missing words**, not misread
letters:
- **stray marks at the edges:** "| Dish soap", "�Pasta: 500g", ". Coffee beans 250g",
  "Orange juice 1L -", "Light bulb LED *";
- **leftover numbers from other columns:** "Hand cream 31G73 303", "Toothpaste 26 20.69",
  "Oat biscuits 3 0 5.23", "Garden gloves 2% 24.26".

On real CORD receipts, item names often start with the quantity ("1 TRUFFLE CREAM"), so only 6 of
142 names on rows matched by amount are exactly right (bench-real dev).

## What real names look like (CORD train, 2,100 item names)

- About 3% end in a bare number ("PAKET DOSIRAK 3"), and about 1% start with a symbol
  ("[RICHE] …", "* MINERAL WATER", "#F11 …").
- So "strip all numbers and symbols at the edges" would damage real names. The rule needs
  evidence that a piece is not part of the name.

## Evidence that a piece is junk (measured on the E25 photos)

1. **A column gap.** Words inside a true name are at most 2.3 character heights apart (1,220
   gaps, median 1.0). Leftover numbers sit across wider gaps: "cream … 31G73" at 13.9 and
   "Toothpaste … 26" at 5.5. These are pieces of the quantity or price columns.
2. **A mark only one OCR view saw.** Pure marks ("|", "-", ".", "�<") have OCR agreement
   0.12–0.3; real words are mostly at 0.6–1.0.
3. **A symbol that real names never use at an edge.** The symbols real names use at their edges
   are learned from CORD train ("[", "#", "*", "(", "-"). "|" and "�" never appear.

## Proposed rule

For each item row read by OCR (never a text layer):
1. **Split the description at a column gap** wider than G character heights. Keep the part with
   the most letters; the rest goes to the evidence as role "other". G is fitted on dev data: the
   bench-v1 dev photos and the CORD dev gold names (the largest gap inside a real name, plus a
   safety step).
2. **Drop an edge word without letters or digits** when its OCR agreement is below A, or its
   symbol never starts or ends a real name in CORD train. A is fitted on the same dev data.
3. **Strip a glued edge symbol** from the first or last word ("�Pasta:" → "Pasta") only if that
   symbol is not one real names use (learned set).
4. **A leading whole number before a name, on a row with no quantity,** becomes the row's
   quantity when quantity × unit price = amount confirms it (CORD's "1 TRUFFLE CREAM 50.000").
   Otherwise it stays in the name.

Each row changed this way gets the note `name_trimmed`; the evidence keeps every word.

## How it is measured

- **E25 photos:** item names right (1,077 after fix 3b) and right→wrong, which must be 0.
- **bench-real dev:** item names on matched rows (6 of 142 today), right→wrong 0, and field
  metrics unchanged; 0 accepted wrong.
- **Synthetic text-layer snapshot (150):** unchanged. A text layer is exact and never trimmed.

## Decisions for you

1. **Leading quantities (step 4):** include them (recommended: they are most of CORD's name
   errors), or leave them for later.
2. **Fitting data for G and A:** bench-v1 dev photos plus bench-real dev, as for fix 3b
   (recommended).
