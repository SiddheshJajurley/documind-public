# ADR-0034: Human review edits values beside the machine's, under optimistic locking, with an append-only audit

- **Status:** Accepted (your decision, 2026-10-26: "start Phase 4 ... 4.1 review editing first")
- **Date:** 2026-10-26

## Context

The review page could show why a document needed review but not fix it: no corrections, no
approval, no record of who decided what.

## Decision

- **Values:** a reviewer's value is stored **next to** the machine's (`extractions.reviewed`), never
  over it; the *effective* value is the reviewer's when there is one. Each field records its state
  (`confirmed`, `corrected`), who, when and an optional note.
- **Rules re-run** on the effective values after every save (`review.recheck`), so the reviewer sees
  the arithmetic pass once a digit is fixed.
- **Approval** requires the required values (total, date, document number) and every failed rule
  either fixed or explicitly overridden with a note. **Rejection** requires a note. Once decided, an
  extraction is final (409 `already_decided`).
- **Optimistic locking:** every write names the `version` it was based on; a stale version gets
  409 `version_conflict` and writes nothing (two reviewers, two tabs). The row is also locked
  during the write.
- **Audit:** `review_events`, append-only; a database trigger refuses UPDATE, and DELETE unless the
  transaction sets `documind.purge = on` (document deletion, Stage 4.3).
- **Access:** a static API key (`DOCUMIND_API_KEY`, header `X-API-Key`) on the write endpoints when
  set; the stack binds to 127.0.0.1. Reviewers are names, not accounts (accounts: Phase 6).
- **Training data:** `documind admin export-corrections` writes approved reviews as JSONL (machine
  values, effective values, which fields were corrected) for Phase 5.

## Consequences

- Tested: 7 database tests (correction and recheck, the 409 on a stale version, approval rules,
  rejection note, append-only audit, API key, export); a full review session in the browser
  (correct a misread document number, all checks pass, approve, history shown) and a concurrent
  edit refused with a clear message.
- The output schema (`invoice/1.0.0`...) is unchanged: the review block lives in the API's
  extraction envelope (`review`: fields, values, checks, blockers), not in the machine result.
