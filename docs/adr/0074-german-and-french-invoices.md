# ADR-0074: German and French invoices are read, and always go to review

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

On public German and French invoices DocuMind found no total at all: the lexicon was English.

## Decision

- `extraction/languages.py` holds the German and French labels, titles, table headings and
  supplier labels. They are used only when `detect` finds at least three of that language's
  invoice words on the page, and more of them than English ones. Otherwise the code runs as before.
- On such a page a comma is the decimal mark and dates are day first, unless the page proves
  another date order or the settings give another decimal mark.
- **The document always goes to review** (`language_unproven:de` or `:fr`). The 0.5% error target
  was proven on English documents only. Removing this needs calibration evidence per language.

## Consequences

Public ZUGFeRD samples, text layer and rules only (no OCR check), split **by supplier** before the
documents were read. The held-out suppliers were run once, after the code was committed:

| Values right | Development, 82 | Held out before, 36 | Held out after, 36 |
|---|---|---|---|
| Total | 77 | 0 | 30 |
| Subtotal | 80 | 0 | 34 |
| Tax | 76 | 0 | 25 |
| Invoice number | 81 | 2 | 20 |
| Date | 80 | 1 | 21 |
| Supplier | 59 | 7 | 20 |

A credit note's amount that is right except for its sign counts as right (4 totals in development,
1 held out). All five French samples come from one supplier, in the development set, so **French has no held-out result**. The files are samples from
a few producers, not independent real invoices.

Known gaps, left as measured (the held-out files are now spent and must not be used for tuning):

- "inkl. USt." beside the gross amount is read as the tax (2 held-out invoices);
- "Zahlbetrag" (amount due after a prepayment) is taken as the total when no better label is read;
- some invoice numbers and dates printed without a known label.
