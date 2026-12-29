# ADR-0007: Extractors propose candidates; a deterministic resolver decides

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

The core requirement: the system must never silently invent a missing field, and must distinguish
extracted, inferred, missing and review-required values. Extraction methods will change over time
(rules → optional LLM → optional fine-tuned model). If each method also decided statuses and
conflicts, every new method could weaken the guarantee.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Extractors output `Candidate`s (value, raw text, tokens, method, score). A shared deterministic pipeline — normalize → resolve → link evidence → validate → score → review policy — produces the final fields.** | The guarantee lives in one tested place; extractors can be swapped or combined; conflicts become visible | More plumbing; extractors cannot "just return the answer" |
| Each extractor returns final fields | Simple | The guarantee must be re-implemented and re-tested per extractor; no way to combine methods |
| An end-to-end model returns the final JSON | Least code | Statuses, evidence and conflicts would depend on model behavior, not on code |

## Decision

Candidates plus the resolver. In detail:

- **Resolution:**
  - Group candidates by their normalized value.
  - One group → `extracted`.
  - Several groups → apply the recorded tie-breaker rules in order (an arithmetic rule only one
    candidate satisfies; then label priority). If none applies → `conflict`, with value `null`.
  - No candidates → `missing`.
- **Inference rules** (for example `due_date = invoice_date + net_days`) run after resolution. They
  produce `inferred` candidates that name the rule and their inputs. They never overwrite an
  `extracted` value. A disagreement becomes a candidate for the reviewer (proposal F.2, line 2).
- **Evidence linking** grounds every value in IR tokens. Values that cannot be grounded are
  `unlocated` and are never auto-accepted (ADR-0008).

## Rationale

This separates probabilistic proposal from deterministic decision. Swapping or adding an extractor
can only change *which candidates exist*, never the rules about what is shown as fact.

## Consequences

- The resolver and the inference rules carry versioned rule IDs that appear in the output.
- Grounding needs careful handling of repeated values (`100.00` appears three times), measured by
  E05.

## Verified facts relied on

None for the decision itself. The LLM option it enables relies on RUN-1 and RUN-2 (schema-constrained
output).

## Reconsider when

A single model demonstrably produces grounded values (verified coordinates) with lower silent
error than the candidate pipeline on the frozen test set. Even then, keep the resolver as the gate.

## Validating experiments

- **E02** (rules on unseen templates; top-5 risk #3): tests that rule candidates are a useful
  baseline.
- **E05** (grounding oracle; top-5 risk #4): tests the linker.
- **E06**: tests combining rules with LLM candidates.
