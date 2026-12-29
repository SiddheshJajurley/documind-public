# ADR-0072: Evidence of a misread becomes a discrepancy that blocks approval until a person fixes or keeps the value

- **Status:** Accepted (your decision, 2026-11-15: "Approve, start S1")
- **Date:** 2026-11-15

## Context

On the synthetic phone receipt photo-7343, the "Garden gloves" row was stored as **370**. The
system had evidence that this was wrong:

- the row note `amount_no_decimal_point`;
- a re-read voting 5.70 in 4 of 6 reads;
- an item sum that could not be checked because 4 rows were unreadable.

Approval was still not blocked, for two reasons. `approval_blockers` counts only *failed* rules,
and R-ARITH-001 was `unable_to_evaluate`. And line items cannot be edited, so the evidence could
not be acted on. The same receipt has a row where the majority of re-reads is wrong (29.12 by 4
reads; quantity × unit price says 29.72). Design and measurements:
[VERIFICATION_DESIGN.md](../VERIFICATION_DESIGN.md).

## Alternatives

| Option | For | Against |
|---|---|---|
| Better wording in the UI only | No backend change | Nothing is enforced; a client can approve anyway; rows still cannot be fixed |
| Apply the re-read vote automatically when it differs | Fixes this case | Wrong on Paper towels (the majority is wrong); silently changes machine output |
| One blended "risk score" per value | One number to sort by | Mixes OCR agreement, calibrated confidence and rules into an unproven, uncalibrated number (against ADR-0037 and ADR-0062) |
| **Rule-based discrepancies with candidates, editable rows, server-side blocking** | Every flag is explainable; signals stay separate; nothing changes without a person | More receipts need a fix before approval; the rules are hand-written and must be measured |

## Decision

- A pure **discrepancy engine** (`documind.verification`) reads the stored result and the
  reviewer's values. It reports discrepancies (critical / warning / informational, by fixed
  rules), each with its signals kept apart, the evidence boxes, a crop, and **candidates**
  labelled with their source and support. The machine value is never changed and a vote is never
  presented as verified.
- **Line items become editable** beside the machine's rows (`extractions.reviewed_items`,
  migration 0008), with the same locking and the append-only audit, which now records the
  original machine value.
- **An open critical discrepancy blocks approval** on the server. It closes when the value
  changes, or when a person keeps the value with a required reason. The rule overrides of
  ADR-0034 do not close it.

## Rationale

The reviewer must see the strongest evidence first and must not be able to approve over it
unknowingly. Hand-written rules can be read and checked, and each one has a stated reason. A
blended score would have to be calibrated before it meant anything, and the project's rule is
not to show a confidence that is not proven (ADR-0062).

## Consequences

- More OCR'd receipts will need a row fixed or a value kept before approval. S5 measures how
  many.
- The API's review envelope gains `items`, `discrepancies` and `counts`; the UI branch consumes
  them.
- Auto-accepted extractions are not reopened (an extraction-side change, for a later ADR).

## Reconsider when

- The measured false-positive rate of critical discrepancies makes reviewers keep values without
  reading them, e.g. more than half of the critical flags on correct values in S5.
- A learned verifier can prove an error bound per discrepancy kind, as ADR-0062 does for fields.

## Validating experiment

S5 on the dev splits. If critical discrepancies miss a large share of the wrong money values, or
flag mostly correct ones, the rules are wrong. The numbers will be added here.
