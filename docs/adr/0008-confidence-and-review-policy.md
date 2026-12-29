# ADR-0008: Engine confidence and field confidence kept separate; calibrated field confidence; rule-based review first

- **Status:** Proposed. One part is accepted: in version 1, no `inferred` value is
  auto-accepted (decision M-7, approved 2026-10-21). The rest of this record is still open for review.
- **Date:** 2026-10-21

## Context

OCR engines report a recognition score per word or line [OCR-1, OCR-6, OCR-8]. Those scores answer
"are these pixels this string?", not "is this the right invoice total?". The review policy needs
the second probability. We will have little labeled data for months.

## Alternatives

| Option | For | Against |
|---|---|---|
| Use the OCR score as the field confidence | Free | Wrong quantity. A perfectly read PO number assigned to the invoice-number field gets a high score. |
| A hand-weighted score mixing features | Quick | Not a probability; thresholds mean nothing; no way to check it |
| **A calibrated model over features** (engine min/mean, extractor score, candidate margin, agreeing extractors, label distance, repairs applied, validation outcomes, page quality), fitted with isotonic or logistic regression on the dev split. **Before that, explicit rules.** | Produces a checkable probability (ECE, reliability diagrams); selective prediction becomes principled [PAP-21, PAP-22] | Needs labeled data; must be re-fitted when components change |
| Conformal prediction | Distribution-free guarantees [PAP-23] | Its assumptions (exchangeable data) and the small data volume make it a later experiment, not a default |

## Decision

- Store `engine_confidence` (per evidence item) and `p_correct` (per field) separately.
- `p_correct` stays `null` until a calibrator fitted on bench-v0 dev exists (Phase 4, **E07**). The
  output never presents an uncalibrated number as a probability.
- The review policy is deterministic code with reason codes (proposal E.5). Until E07, it uses
  rules only. Afterwards it adds per-field thresholds on `p_correct`, chosen on dev for a target
  risk.
- **An `unlocated` or `partial` value is never auto-accepted. An `inferred` value is never
  auto-accepted in version 1** (decision M-7).

## Rationale

The spec requires keeping the two confidences apart. Calibration plus risk-coverage analysis is the
standard way to turn scores into review decisions whose error rate can be checked.

## Consequences

- Each calibrator is versioned and tied to the pipeline config it was fitted on. Changing the OCR
  engine invalidates it.
- The honest bound on the silent-error rate depends on data volume. With zero errors in n
  auto-accepted documents, the 95% upper bound is about 3/n (proposal I.4).

## Verified facts relied on

OCR-1, OCR-6, OCR-8, PAP-21, PAP-22, PAP-23.

## Reconsider when

- Calibration error per template group is much worse than overall, which points to
  over-confidence on unseen suppliers. Consider group-aware recalibration or more conservative
  thresholds.
- Or enough data exists to try conformal methods.

## Validating experiment

**E07** (top-5 risk #5): grouped cross-validated calibration on dev; risk-coverage with bootstrap
bands; the rule-of-three bound at the chosen threshold.
