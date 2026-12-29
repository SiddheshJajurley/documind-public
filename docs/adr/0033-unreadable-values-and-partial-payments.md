# ADR-0033: An unreadable printed value and a partial payment go to review

- **Status:** Accepted (your decision, 2026-10-26: "build E14 and the rule fixes as designed")
- **Date:** 2026-10-26

## Context

E14 broke one value at a time on 60 correct documents (1,920 cases). Two holes the rules could
close:
- **82 documents accepted without a value the page prints.** A misread like "15,89198" makes the
  subtotal unparseable, so it is *missing*; the subtotal is not a required field, the arithmetic
  rules cannot run without it, and the invoice was accepted.
- **37 documents accepted with a wrong "amount paid".** R-PAY-001 passed any paid ≤ total as a
  partial payment, and a misread digit looks exactly like one.

## Decision

1. If a field's **label is printed but its value cannot be read**, the field gets the review
   reason `value_unreadable` (`extraction/extract.py: _unreadable_values`).
2. **R-PAY-001** fails, as a warning, when the amount paid is less than the total: a partial
   payment is legitimate but rare, and a person checks it. The total is never changed for it.

## Consequences

- E14: silent-missing 82 → 0; silent-wrong 299 → 262 (amount paid 37 → 0); 0 false alarms on the
  60 clean documents; bench-v0 dev rerun to confirm (see `docs/ERROR_INJECTION_DESIGN.md`).
- Documents with real partial payments now go to review.
- The remaining silent cases (document number, supplier name, receipt dates, tax within a cent)
  need information a single page does not have; they stay covered by ADR-0026, ADR-0029 and the
  agreement rules, and are listed in `experiments/E14-error-injection/README.md`.
