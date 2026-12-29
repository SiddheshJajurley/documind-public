# ADR-0065: FATURA's printed arithmetic and dates are random; the rules stay as they are

- **Status:** Accepted
- **Date:** 2026-11-11

## Context

ADR-0063 and the ADR-0064 design found that FATURA invoices fail R-ARITH-002 (total = subtotal
+ tax, with any printed adjustments) and R-DATE-002 (due date not before the date) very often,
while their fields score well. Were the rules wrong for real invoices (discounts, shipping,
rounding), or the data?

## What was measured (train data only, `experiments/E33-rules-and-receipts/analyse_rules.py`, no OCR)

Over the 900 FATURA **train** invoices read for ADR-0064:

| Rule | Fails | Of which every value involved was read correctly |
|---|---|---|
| R-ARITH-002 | 554 | 501 |
| R-DATE-002 | 266 | 266 |

The readings are right. So the **gold labels themselves** were checked, without our OCR:

| FATURA gold labels | Count |
|---|---|
| Invoices with a subtotal and a total | 510 |
| Of those, total = subtotal, or subtotal + tax | **0** |
| Invoices with a date and a due date | 540 |
| Of those, due date before the date | **266 (49%)** |

Two examples, as printed on the page: subtotal 161.72, "GST(7%)" 11.32, total 165.45 (it
should be 173.04); a "DISCOUNT(3.4%)" invoice whose total (461.82) is above its subtotal
(461.65). FATURA's generator fills the amounts and dates independently, at random.

## Decision

No change to the rules. A document whose own printed numbers do not add up, or whose payment
is due before it was issued, is exactly what a careful clerk would query; review is right.

FATURA stays useful for what it measures well (reading fields from many layouts, F1 0.976 on
its test split) but **cannot measure acceptance**: none of its invoices is internally
consistent. Acceptance is measured on bench-v1 (synthetic but consistent) and, later, on real
consistent invoices.

## Consequences

- bench-real's accepted count stays 0 on FATURA by construction; that is not a defect.
- The calibration's `failed_rules` feature is trained partly on FATURA rows where a rule fails
  with every value right. It learns that a failed rule says less than it should. A refit could
  drop FATURA's rule features (follow-up, measured on dev before adopting).

## Reconsider when

A real, consistent invoice set (one where the gold adds up) shows rule failures on correctly
read values: then the rules, not the data, are wrong.

## Validating experiment

Rerun `experiments/E33-rules-and-receipts/analyse_rules.py`'s gold check on any new invoice source before using it to
measure acceptance: its share of invoices that add up must be near 100%.
