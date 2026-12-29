# Remediation backlog

## Status (2026-12-23)

"Addressed" means merged and deployed. The acceptance criteria below were not all re-checked one by one.

| Task | Status |
|---|---|
| R-01 backups | Partly: catch-up and drill in PR #3. **Open: the encrypted off-machine copy** |
| R-02 to R-07 | Addressed: PRs #7, #8, #9, #10, #11, #12 |
| R-08 merge rule | **Open**: GitHub Pro, a public repository, or a written rule |
| R-13 recover stuck work | Partly: retry commands in PR #16 |
| R-21 accepts use the approval checks | Addressed: PR #16 |
| R-23 supplier memory and indexes | Partly: less data loaded and an index in PR #17 |
| R-25 code identity in the fingerprint | Addressed: PR #16 |
| All others | Not reassessed since the audit |

Ordered by risk, then dependency. Each task names the findings it closes (F-nn, see [FULL_APPLICATION_AUDIT.md](FULL_APPLICATION_AUDIT.md)), what it depends on, and its acceptance criteria. Every task ships with the regression tests listed in [TEST_COVERAGE_GAPS.md](TEST_COVERAGE_GAPS.md), and keeps the modular monolith.

**Rule for every task:** a fix includes a test that fails before it and passes after. CI must be green before merging. Database changes are additive migrations: no destructive downgrades, no rewriting deployed migrations.

## Wave 0: before any real financial document is processed

These close the paths by which a wrong amount can be accepted or an approved record can change, and the gaps that would lose data. No dependencies unless stated.

### R-01 · Merge the backup fix and add an encrypted off-machine copy (F-06, F-26, F-33)
- **Depends on:** PR #3 (green, open).
- **Work:**
  - Merge PR #3.
  - Copy each new backup automatically to a second location (a USB drive or network share), encrypted.
  - In the restore drill: skip `.partial` folders, and run `fsck` against the restored copy.
  - Tar the files before dumping the database, or exclude `.incoming-*` and tolerate files that change.
- **Acceptance:**
  - A backup appears within 1 minute of the laptop waking after a missed 02:30.
  - The backup container turns unhealthy when the last backup is more than 26 h old (tested).
  - An encrypted copy exists off the laptop, and `verify_prod` checks its age.
  - A drill on a non-empty database restores the database and every referenced file, runs `fsck` clean, and records a measured RTO.
  - The drill never selects a `.partial` folder (tested).

### R-02 · The worker never overwrites a reviewed or approved extraction (F-01)
- **Work:**
  - `start_attempt` and `finish` become conditional: they do nothing unless `status IN ('queued','running') AND review_status IS NULL`.
  - `save_part` does nothing on conflict when the existing row is reviewed.
  - A re-run that finds the row reviewed logs a warning and leaves it untouched.
  - Add the CHECK constraint `review_status IS NULL OR (status = 'succeeded' AND result IS NOT NULL)`; this is an additive migration.
- **Acceptance (db tests):**
  - Approve, re-run with a pipeline that returns different values: `result`, `version`, `status` and `review_status` are unchanged.
  - The same holds while a review is in progress.
  - Re-running after an error leaves `result` intact.
  - A direct UPDATE that would break the CHECK constraint fails.

### R-03 · Compare text-layer amounts and dates as parsed values; check currency and line items (F-02)
- **Work:** in `pdf/trust.py`:
  - Compare amount and date fields by their parsed values, in both locale readings, not as stripped digits.
  - Add `currency` and line-item amount, quantity and unit-price cells to the checked set.
- **Acceptance (unit tests):**
  - `12340.0` against a printed `1234.00` is a mismatch.
  - `-1,000.00` against `1,000.00` is a mismatch.
  - `10/2/2026` against `1/02/2026` is a mismatch.
  - `1,234.56` against `1.234,56` still matches.
  - A synthetic PDF with a hidden text layer scaling every amount by 10 goes to review (integration test with a real engine).

### R-04 · Keep the readability verdict when re-deciding after the cross-check (F-03)
- **Work:** `with_review` keeps the original decision's page-level reasons and its retake. Pass readability through, or merge the decisions so the result can only become stricter.
- **Acceptance:**
  - Unit: an extraction decided `retake_photo` or `human_review` stays at least as strict after `with_review(x, {})`.
  - Integration: a mixed PDF (text page plus an unreadable scan page) is not accepted.

### R-05 · Store printed adjustments and tolerance in the result and use them in review (F-04)
- **Work:**
  - Serialise `adjustments` and `settings.tolerance` into `result`.
  - `review.recheck` passes both.
  - Bump the result schema's minor version (additive).
- **Acceptance:**
  - Unit: with subtotal 100.00, a printed service charge of 10.00 and an OCR total of 100.00, R-ARITH-002 fails in review exactly as at extraction.
  - With a printed discount, a correct total passes in review.
  - Results without the new key (older extractions) keep today's behaviour.

### R-06 · Retyping the machine's value counts as confirming it (F-07)
- **Work:** compare reviewer input with the machine value numerically (Decimal) for money and quantities, so an equal value is a confirmation. A critical reading discrepancy then needs its note.
- **Acceptance:**
  - Unit: machine `"370"`, reviewer `"370"` gives the event `confirm_item`, the discrepancy `lost_decimal` stays open until a note is given, and approval stays blocked.
  - The same holds for header fields.

### R-07 · Close the quick security defects (F-17, F-18, F-19, F-22 password echo)
- **Work:**
  - `login.js`: `new URL(next, location.origin).origin === location.origin`.
  - Caddy: a working query-strip filter (a `regexp` filter on `request>uri`, or delete the field).
  - Upgrade opentelemetry-api to 1.45.2 or later, and run pip-audit and Trivy weekly.
  - Sign-in validation errors must not echo `input`.
- **Acceptance:**
  - A browser-level test (or a node URL test) proves `/\evil.example` and `/%09/evil.example` resolve to `/`.
  - `caddy adapt` output shows the filter with actions, and a test stack's log has no query string.
  - `security_check.py` passes with a fresh report.
  - A 422 from `/v1/session` contains no password.

### R-08 · Decide and document the CI merge rule (F-30)
- **Depends on:** the owner's choice: GitHub Pro, a public repository, or a written rule.
- **Acceptance:**
  - Every PR to `main` has a green CI run on its final commit before merging.
  - Merges are serialised: no merge while CI runs for another.
  - The rule is written in CONTRIBUTING or the roadmap.

## Wave 1: before wider use (more reviewers, a pilot, or any downstream consumer of "approved")

### R-09 · Approval integrity: record what was approved; validate overrides (F-12)
- **Depends on:** R-02.
- **Work:**
  - The approve event stores a SHA-256 of the canonical effective values (fields, items, resolutions) and the extraction fingerprint.
  - Overrides must name rules that failed at approval time.
- **Acceptance:**
  - The event carries the hash.
  - A later change to the stored values is detectable by recomputing it (test).
  - `overrides=["R-FAKE"]` gives 422.

### R-10 · Separation of duties, configurable (F-08)
- **Depends on:** R-09.
- **Work:** a setting requiring a second person to approve when the approver also resolved a critical discrepancy or overrode an arithmetic rule. Optionally, add an amount threshold.
- **Acceptance (with the setting on):** the same person resolving and approving gets 403, and a second reviewer can approve. With it off, today's behaviour stays.

### R-11 · Audit trail that credential holders cannot rewrite unnoticed (F-09, F-10, F-25, F-34)
- **Work:**
  - The app and worker connect as a non-owner role with INSERT and SELECT only on `review_events`.
  - Purging happens only through a SECURITY DEFINER function owned by a separate role, which writes a tombstone.
  - A BEFORE TRUNCATE trigger.
  - `fsck` reports dangling events but does not delete them.
  - Migration downgrades refuse to drop non-empty audit or correction columns.
  - `delete_document` locks the extraction rows before deleting events.
- **Acceptance (db tests):**
  - As the app role, `SET documind.purge` plus DELETE fails, and TRUNCATE fails.
  - `fsck --repair` leaves events in place.
  - Downgrading 0008 with data present raises.
  - The delete-versus-review race leaves no event behind.

### R-12 · Retention that respects financial records (F-11)
- **Work:**
  - Retention skips approved documents unless a separate financial-retention period (years) has also passed.
  - A deletion reason is required.
  - Personal-data deletion of approved records keeps the financial event summary.
- **Acceptance:**
  - `purge_older_than` leaves approved documents younger than the financial period.
  - DELETE with no reason gives 422.

### R-13 · Recover stuck work (F-13, F-35, F-43)
- **Work:**
  - An `admin requeue <extraction>` command.
  - `fsck` reports `queued` rows with no job older than N minutes.
  - `run_extraction` wraps the post-processing transaction so a failure ends `failed`, not `running`.
  - The stuck repair uses `WHERE status = 'running'`.
  - `fsck` tolerates a vanished temp file.
- **Acceptance (db tests):**
  - A failing `defer` followed by a re-upload is recoverable with `requeue`.
  - `put_bytes` raising `OSError` leaves `failed`.
  - A job that finishes during `fsck` stays `succeeded`.

### R-14 · "Latest reading" is one whole reading (F-14)
- **Work:** choose the latest `config_sha256` per document, then all its parts. Show an approved earlier reading as approved until a newer reading is decided.
- **Acceptance (db test):** with reading A in two parts and a newer reading B in one part, the Overview sums only B. An approved A stays in "Approved".

### R-15 · Live list without resource exhaustion (F-15)
- **Work:**
  - One shared LISTEN connection fanning out to asyncio queues.
  - A per-principal and global stream cap.
  - The session re-validated every N heartbeats.
- **Acceptance:**
  - 100 open streams leave `/healthz` under 100 ms and use one extra database connection.
  - A stream ends within one heartbeat after sign-out.

### R-16 · Sign-in throttling (F-16, F-46)
- **Work:**
  - A semaphore (2–4) around password verification.
  - Per-client or global rate limiting.
  - Lockout with growing delays instead of a hard lock.
  - Log refusals and locks with the normalised username.
- **Acceptance:**
  - 40 parallel sign-ins never exceed the API's memory limit (test stack).
  - `admin` is still able to sign in after a burst of wrong passwords from another client.
  - A lock produces a log event.

### R-17 · Scoped, named API keys (F-20)
- **Work:**
  - Keys stored hashed in the database, each with a name and an allowlist (default: upload, plus reading the extractions of its own uploads).
  - Documents record their uploader.
  - Key identity appears in logs.
- **Acceptance:** a key gets 403 on `/v1/events`, on another uploader's file and on the overview. Rotating a key needs no restart.

### R-18 · Currency-aware money input (F-21)
- **Work:**
  - Reject input with more decimals than the currency's ISO 4217 minor units (default 2).
  - Check that the currency code is a valid ISO 4217 code.
  - Never round silently.
- **Acceptance:** `1.234` in USD gives 422, `12.345` in KWD is accepted unchanged, and `XYZ` gives 422.

### R-19 · Error contract (F-22, F-38, F-40)
- **Work:**
  - Exception handlers for validation, HTTP and unhandled errors, all returning problem+json without echoing input.
  - Stored error messages are kept internal; the client gets a code.
  - The UI redirects to sign-in on 401 and shows the problem `title` and `detail`.
- **Acceptance:** contract tests for 404, 422 and 500 bodies, with no internal path in an extraction's error. The UI test shows a redirect on 401.

### R-20 · Verify originals on read (F-24)
- **Work:**
  - `BlobStore.read` (or the worker and download paths) checks the hash and refuses a mismatch.
  - `put_bytes` rewrites a file whose content does not match its name.
  - `fsck` scheduled weekly.
- **Acceptance:** a tampered blob makes the worker fail with `blob_corrupt` and the download return 409, and re-uploading the authentic bytes repairs it.

### R-21 · Automatic accepts go through the same checks as approvals (F-28)
- **Depends on:** R-03, R-04, R-05.
- **Work:**
  - The extraction decision consults the discrepancy engine; any open critical discrepancy means review.
  - A duplicate check against all approved and accepted documents (supplier plus number), not only memory-confirmed ones.
- **Acceptance:**
  - A fixture with a lost-decimal row is not accepted.
  - A second copy of an accepted invoice goes to review.

### R-22 · Monitoring and alerting (F-27)
- **Work:**
  - A metrics token, or an internal-only metrics port.
  - Gauges for the age of the oldest queued job and worker heartbeat; a worker health check.
  - An alert path that reaches the owner: backup age, worker down, queue age, disk.
- **Acceptance:** stopping the worker raises an alert within 5 minutes, as does an expired backup.

### R-23 · Bounded supplier memory and the two indexes, measured (F-29)
- **Work:**
  - Select only the needed JSON paths.
  - Indexes on `extractions(review_status)` and `extractions(page_image_sha256)`, justified by `EXPLAIN (ANALYZE, BUFFERS)` before and after on a seeded database (10k documents).
- **Acceptance:** recorded plans and timings before and after, and memory per job independent of history size.

## Wave 2: evidence before more automation

### R-24 · A real-PDF benchmark for the automatic-accept path (F-05, F-44)
- **Work:**
  - A versioned set of real, licence-cleared supplier PDFs with labels, split by supplier into calibration and blind test.
  - Report accepted-wrong with Clopper–Pearson bounds and denominators.
  - Fix the "0 accepted" presentation.
  - Score CORD date and number.
- **Acceptance:** the `text_layer` bar is re-proven on real calibration data, or the path is switched to review-only. The blind test is run once.

### R-25 · Code identity in the fingerprint (F-23)
- **Work:** include a pipeline version derived from the code (the package version bumped by CI on behaviour changes, or a hash of the extraction modules) in the fingerprint.
- **Acceptance:** a change to a rule changes the fingerprint (test), and re-uploads after a fix are re-read.

### R-26 · Hardening and housekeeping (F-31, F-32, F-36, F-37, F-39, F-41, F-42, F-45, F-47, F-48, F-49)
- **Work:**
  - Resolution bases include every operand.
  - The Overview shows a count, not a sum, for documents with no currency.
  - The CHECK constraints.
  - The audit action name.
  - Move the review service out of `app.py` and add import-linter contracts.
  - Disable the row button while a critical discrepancy is open.
  - Stream uploads with an early size limit.
  - Page identity in evidence.
  - `cap_drop`, `pids_limit`, a non-root llm and Compose secrets.
  - Bring the docs up to date.
  - A Host check in development.
- **Acceptance:** each item has its own small test or `caddy adapt` / `docker inspect` evidence.

## Deliberately wait

Do not build these until a concrete need and the Wave 0–1 controls exist:
- **Multi-tenancy (F-50).** Design it with R-17 (owners) and R-11 (roles), not before.
- **Payments, payment instructions, journal posting, FX conversion.** They depend on approval integrity (R-02, R-09, R-10, R-21) being proven first. Invariants 10–13 become testable only then.
- **Splitting into services.** Nothing measured shows the monolith is a limit. Do R-15 and R-23 first.
- **Training the LiLT tagger.** Only after R-24 shows where the real errors are (ADR-0067's cross-fit plan).
