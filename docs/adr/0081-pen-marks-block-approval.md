# ADR-0081: A pen mark must be answered before a document can be approved

- **Status:** Accepted (not deployed)
- **Date:** 2026-12-23

## Context

ADR-0080 sends a PDF with pen marks to a person and shows where they are. But the page then said
"Ready to approve": approval was stopped only by missing values, failed rules and open critical
discrepancies. The old printed total passes every rule, so a reviewer could approve it without
looking at the pen mark.

## Options

| Option | For | Against |
|---|---|---|
| A warning on the page | Nothing to click | Easy to miss; the API would still approve |
| Make marks critical discrepancies | Reuses that flow | Keeping a value would need a written reason, and most marks are ticks and circles |
| **An approval blocker, cleared by checking that value** | One click ("Machine value is right"), recorded with a name | One more click per mark |

## Decision

`review.unchecked_marks` lists what no person has answered, and `approval_blockers` includes it. The
server decides this again at the moment of approval.

| Mark | Cleared by |
|---|---|
| On or beside a field | Confirming or correcting that field |
| On a line-item cell | Confirming or correcting that cell, or removing its row |
| A drawing note anywhere on the page | Ticking "I have looked at the notes", sent in `overrides`; it needs no note and is kept in the approval's audit event |

The first two cannot be ticked off.

## Consequences

- A document already waiting for review with pen marks is blocked too, from the stored result.
- Documents already approved are not looked at again.
- An API client that approves marked documents without checking them now gets 422.

## Verified by

`tests/unit/test_unchecked_marks.py`, `tests/integration/test_verification_api_db.py`.
