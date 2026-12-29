# ADR-0075: Changed code reads a file again, accepts pass the approval checks, stuck work can be retried

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-12-22

## Context

Three gaps between what the system promises and what it did:

1. **A fix did not reach a file already read.** The extraction fingerprint (ADR-0069) covers
   settings, models and learned files, but code only through a version number nobody bumps
   (named there as a limit). After ADR-0073 fixed cut invoice numbers, uploading the same file
   again returned the old, wrong reading.
2. **An automatic accept passed fewer checks than a person's approval.** Approving needs every
   required value, no failed rule and no open critical discrepancy (ADR-0072). The discrepancy
   engine ran only when somebody opened the document.
3. **Failed work stayed failed** (audit F-13). An error while storing a result left the row
   `running`; a job that was never queued left it `queued` for ever; and uploading the file again
   returned that same dead row.

## Decision

- **Fingerprint version 3** adds the hash of the source that reads documents, and the versions of
  the libraries that render and decode pages. The code that cannot change a reading is listed
  (`NOT_READING`); everything else counts, so a forgotten module costs a needless read, never a
  stale result. Line endings do not count. It is computed once per process.
- **`pipeline/finalize.py`** is the one step between extraction and storage: the supplier memory,
  then the accept check. The worker and the evaluation harness both use it. An accept that could
  not be approved as it stands goes to a person, with `approval_check:<blocker>` as the reason.
  It can only make a decision stricter.
- **Delivery notes** print quantities, not prices, so a row without a unit price needs no amount.
  The discrepancy engine flagged every such row as critical, which also blocked a person's
  approval (engine version 2).
- **`run_extraction`** treats storing the result as part of the run: any error ends it `failed`
  (or `queued` for the next try).
- **`python -m documind admin requeue [ids]`** runs again what failed or lost its job. `fsck`
  reports a `lost_job`: queued for over 10 minutes with nothing in the queue.

## Consequences

- After any deployment that changes reading code, a file uploaded again is read again. Earlier
  readings and their reviews stay as they are; nothing already stored is read again by itself
  (`admin reprocess` does that on request).
- `requeue` resets the run count, so a file that keeps killing workers can be started again, but
  only when a person asks.
- A rejected file is not requeued: the file itself is the problem.

## Measured

On the 122 accepted documents among 2,296 cached results, the check with version 1 of the engine
would have stopped 21, all delivery notes. With version 2 it stops none: it costs no correct
accept there, and it found no wrong one either. Its value is for documents unlike these.

## Verified by

`tests/unit/test_accept_check.py`, `tests/unit/test_fingerprint.py`,
`tests/integration/test_worker_review_db.py`.
