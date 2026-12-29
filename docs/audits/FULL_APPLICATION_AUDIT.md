# DocuMind: full application audit

> **A record of 2026-11-15.** Many findings are fixed since: see the status table in
> [REMEDIATION_BACKLOG.md](REMEDIATION_BACKLOG.md).

- **Commit audited:** `main` at `7fb08d4` (2026-11-15), after PRs #1–#6.
- **Method:**
  - Read-only inspection of the code, migrations, tests, ADRs, Compose files and Git history, in five parallel reviews by area.
  - Every P1 finding, and every P2 finding reported by more than one reviewer, was re-checked against the code by the lead auditor. Some were reproduced with a probe; those findings say so.
  - No application code, migration, database or deployment was changed.
- **Companion documents:**
  - [SECURITY_AND_FINANCIAL_INVARIANTS.md](SECURITY_AND_FINANCIAL_INVARIANTS.md)
  - [REMEDIATION_BACKLOG.md](REMEDIATION_BACKLOG.md)
  - [TEST_COVERAGE_GAPS.md](TEST_COVERAGE_GAPS.md)

## 1. What was executed

| Run | Where | Result |
|---|---|---|
| Full test suite, `pytest tests` | Windows dev laptop; real PostgreSQL 18 and Tesseract 5.5.0 | **759 passed, 6 skipped, 0 failed** (6 min 16 s) |
| Full test suite (CI) | GitHub Actions, Linux, run 43689161000 on `main` | **760 passed, 5 skipped, 0 failed** |
| Fast unit subsets during the reviews | Windows | test_verification 27, ingestion/blob/trust/hostile/proposer 55: all passed |
| `pip-audit` of the environment | Windows | runtime: **opentelemetry-api 1.45.1, CVE-2026-126360** (fixed in 1.45.2); dev/train only: setuptools |
| `caddy adapt` of `docker/prod/Caddyfile` | caddy:2-alpine, read-only | the `request>uri` query filter has `"actions": null` (see F-18) |

**What the skips are:**
- **Tagger tests:** they need the optional `train` extra and a LiLT tokenizer, so they skip on both machines.
- **The CORD-data test:** skips because the dataset isn't downloaded in this checkout.
- **The memory-limit sandbox test:** Linux only, so it skips on Windows.

So no test of the ONNX tagger path runs anywhere.

## 2. Architecture as built

**Shape:**
- One repository and one image, running two processes over one PostgreSQL and one blob volume.
- **API:** FastAPI (`documind/api/app.py`).
- **Worker:** Procrastinate (`documind/jobs/tasks.py`).
- **Production:** one laptop with Docker Compose. Caddy terminates TLS on 127.0.0.1:8443; a llama.cpp container runs the small LLM; a backup container writes nightly dumps.

**Data flow:**
1. **Upload.** `POST /v1/documents` validates the bytes: magic-number sniffing, a size limit, PDF/JPEG/PNG only.
2. **Store.** The original goes into a content-addressed blob store, together with its `documents` row, under a per-hash advisory lock (ADR-0068). An `extractions` row is created, keyed by the extraction fingerprint (ADR-0069).
3. **Queue.** A job is queued.
4. **Parse.** The worker parses in a sandbox child process: page rendering, text layer, image decode.
5. **Read.** It reads each page from the text layer (trusted after a cross-check against OCR, ADR-0029) or by OCR (Tesseract multi-view consensus plus RapidOCR, ADR-0023/0028).
6. **Extract.** Fields and line items are extracted with evidence (page words and boxes).
7. **Validate and decide.** Validation rules run, proposers (LLM; tagger untrained) may add values, then calibrated confidence and the identifier check / supplier memory (ADR-0062/0064). The outcome is `accept | human_review | retake_photo`.
8. **Store the result.** The result is written as JSONB, with a page image.

**Review:**
- A person works in the review workspace. They confirm or correct fields and line items (stored next to the machine values, never over them), resolve discrepancies (`verification/`, ADR-0072) and approve or reject.
- Every action is an event in the append-only `review_events` table.
- Writes use optimistic locking (`version`/`expected_version`) plus a row lock.

**Lifecycle:**
- **Deletion:** removes rows and leaves a tombstone, then removes unreferenced files under the lock.
- **Retention:** optional, runs nightly.
- **`fsck`:** checks that the files and the database agree.

**Boundaries:**
- The modular monolith is right for the scale: one laptop, a few reviewers.
- The weakness is inside it. Review and approval rules live in HTTP route closures (`create_app`, 1,046 lines). The API process imports the whole OCR/extraction stack through `config.py`. Circular imports are hidden behind deferred imports (F-39).
- No evidence calls for splitting into services.

**Not present** (so not defects, but gaps for a financial operations platform): multi-tenancy, payments, journal posting, FX, multi-currency reporting.

## 3. Findings

**Severity:**
- **P0:** financial loss, breach or corruption likely now. *No P0 was found.*
- **P1:** serious; must be fixed before real financial documents are processed.
- **P2:** should be fixed before wider use.
- **P3:** minor.

**Type:** **D** = confirmed defect, **G** = architectural gap, **S** = scalability concern, **R** = recommendation.

**Source IDs** refer to the review notes (A = API/architecture/frontend, B = database/audit/jobs/recovery, C = ingestion/OCR/tests, D = financial/review/locale, E = security/operations).

### P1

#### F-01 · A re-run job overwrites reviewed or approved results (D) · areas 8, 11 · B-01 = D-01 = A-06
- **Location:**
  - `storage/db.py`: `start_attempt` (L124–135), `finish` (L138–168), `save_part` (upsert)
  - `jobs/tasks.py`: `run_extraction`, `retry_stalled_jobs` (L227–232)
- **How it fails:**
  1. A worker commits `finish(succeeded)`, then dies before Procrastinate marks the job done (container restart, laptop shutdown, OOM).
  2. The retrier re-queues the job.
  3. `start_attempt` sets the row to `running` and `finish` writes a new `result`. Neither checks `review_status`, bumps `version` or writes an event.
- **Consequences:**
  - An approved record can change after approval, silently.
  - A reviewer holding the old `version` can confirm values they never saw.
  - Line-item corrections keyed `m<line>` can attach to different rows.
  - On the error path, an approved row can end up with `result=NULL`.
- **Verified:** the lead auditor read the unconditional UPDATEs. Three reviewers found this independently.
- **Impact:** breaks invariant 1 (machine values never silently overwritten) and invariant 6 (stale writes rejected) for the worker.

#### F-02 · The text-layer cross-check ignores decimal points and signs; currency and line items are never checked (D) · area 5 · C-02
- **Location:** `pdf/trust.py` `normalized` (L112–115), `cross_check`; `CHECKED_FIELDS` has no `currency` and no line items.
- **How it fails:** every character except letters and digits is removed before the text layer and OCR are compared. So:
  - `"12340.0"` against a printed `"1234.00"` matches;
  - `"-1,000.00"` against `"1,000.00"` matches;
  - `10/2/2026` against `1/02/2026` matches.
- **Why it matters:** text-layer PDFs are the only documents that are accepted automatically. A PDF with a hidden or overlaid text layer, or a scanner's embedded OCR with a shifted decimal point, can be accepted at 10× or 100× the printed amount. Subtotal, tax and total scaled together still pass the arithmetic.
- **Verified:** the lead auditor read the code. Reviewer C reproduced it (`cross_check` returns `[]`).

#### F-03 · After the cross-check, the decision is re-made without the readability verdict (D) · area 5 · C-01
- **Location:** `extraction/extract.py` `with_review` L501: `_decide(fields, x.validation, None, …)`. Called from `pipeline/process.py` `_cross_check`.
- **How it fails:** a PDF group that mixes a text page with a scanned page loses the scan's `retake_photo` or `human_review` verdict, and becomes `accept` when the cross-check finds no mismatch.
- **Verified:** the lead auditor read the code. Reviewer C reproduced both changes (retake → accept, review → accept). No test covers mixed documents.

#### F-04 · Review re-checks the total without the printed service charge, discount or tolerance (D) · area 6 · D-03
- **Location:** `review.py` `recheck` L138–140 calls `validate(…, Decimal("0"), net, …)` with no `adjustments`. Extraction passes them (`extract.py` L251–255), but `serialize.py` never stores them in `result`.
- **How it fails:** a receipt printing subtotal 100.00, service charge 10.00 and total 110.00, where OCR read the total as 100.00:
  - the machine says R-ARITH-002 fails and sends it to review;
  - review re-checks without the service charge, the rule passes, nothing blocks, and the document can be approved at 100.00.
- **The reverse also happens:** with a printed discount, a correct total fails in review, which forces overrides and builds an override habit.
- **Verified:** the lead auditor read the code. Reviewer D reproduced it.

#### F-05 · The automatic-accept path is validated only on synthetic PDFs (G) · area 16 · C-03
- **Synthetic only:** every PDF in every benchmark manifest is synthetic, and the `text_layer` confidence bar (0.9952) was proven on synthetic rows only.
- **Real data accepts nothing:** the real benchmarks are images (CORD, FATURA, WildReceipt), and they accept **0** documents (ADR-0063/0065/0066).
- **Consequence:** there is no evidence-based bound on the accepted-wrong rate for real supplier PDFs (other fonts, CID maps, scanner OCR layers, rotations). Zero accepted-wrong on zero accepted proves nothing.

#### F-06 · Backups stay on the same disk, unencrypted, with no automated off-machine copy; the sleep bug is still on `main` (G) · area 14 · B-07
- **Location:** `compose.prod.yaml` backup service; `docker/prod/backup.sh`; `docs/runbooks/production.md` L73–74.
- **Single disk:** laptop loss, disk failure or ransomware destroys the data and every backup together.
- **RPO:** up to 24 hours, with no WAL archiving.
- **Plain archives:** dump and file archives hold invoices and personal data in clear text.
- **On `main`:** the backup job still has the sleep bug, which caused 3–4-day gaps. The fix is in open PR #3, which is green and not merged.
- **RTO:** never measured on a non-empty database.

### P2

| ID | Finding | Type | Location | Source |
|---|---|---|---|---|
| F-07 | Retyping the machine's number closes a critical discrepancy without the required reason (`"370"` → `"370.00"` is compared as text, so it counts as a correction) | D | `verification/edits.py` `edit_row` L137–147, `parse_item_value` L68; the same for fields via `review.parse_value` L58 | D-02 (verified) |
| F-08 | No separation of duties: one reviewer can resolve a critical discrepancy, override the failed rule and approve, alone | G | `api/app.py` `resolve_discrepancy`, `approve`; `accounts.Principal.can_review` | D-05 |
| F-09 | "Append-only" audit can be bypassed by any session: `SET documind.purge='on'` needs no privilege, TRUNCATE is not covered, and the app connects as the PostgreSQL superuser | G | migration 0003 trigger L22–35; `compose.prod.yaml` | B-02 |
| F-10 | `fsck --repair` deletes an extraction's whole audit history with no tombstone | D | `storage/lifecycle.py` `_repair` L268–275 | B-03 |
| F-11 | Retention purge and admin deletion remove approved financial records and their trail; the deletion reason is optional | G | `lifecycle.purge_older_than`, `delete_document`; `app.py` delete route | D-06 |
| F-12 | The approve event does not record what was approved (no snapshot or hash of the values); overrides accept rules that did not fail or do not exist | D/R | `app.py` `approve` L715–725, `Decision.overrides` | B-13, A-11 |
| F-13 | Unrecoverable stuck work: (a) if queueing the job fails, the row stays `queued` forever and dedup stops re-queueing; (b) an error after processing leaves the row `running`; (c) a `failed` row has no re-run command | D | `app.py` `upload` L358–363; `tasks.py` `run_extraction` L149–191, `reprocess` | A-03 = B-04, B-05 |
| F-14 | "Latest reading" mixes parts from different readings and hides approved readings after a reprocess, so Overview money totals and queues are wrong | D | `app.py` `_latest_ids` L417–423 (`distinct_on(document_id, part)`, no reading grouping) | A-05 (verified) |
| F-15 | Live-list (SSE) streams each hold one of 40 threadpool slots and a dedicated DB connection with no cap; about 40 tabs or API-key streams stall the API; streams survive sign-out | S/D | `api/live.py` `extraction_changes`; `app.py` `stream_extractions` | E-02 = A-02, A-13 |
| F-16 | Anonymous sign-in runs unthrottled 64 MiB Argon2 hashes in a 1 GB container (OOM, threadpool starvation); five wrong passwords lock any named account, `admin` included | D | `app.py` `sign_in`; `accounts.sign_in`, `PasswordHasher()` | E-03 |
| F-17 | Open redirect after sign-in: `next=/\evil.example` and `next=/%09/…` pass the check | D | `web/static/login.js` `nextPage` L4–8 | E-01 = A-04 (verified) |
| F-18 | The Caddy log filter meant to strip query strings has no actions, so search terms (supplier names, document numbers) and deletion reasons are logged, contradicting threat-model T-LOG-1 | D | `docker/prod/Caddyfile` L36 | E-04 (verified with `caddy adapt`) |
| F-19 | A runtime dependency has a known CVE (opentelemetry-api 1.45.1, CVE-2026-126360); `security/report.json` predates it; scans run only when the lock changes | D | `uv.lock` L1699–1700 | E-08 (verified with pip-audit) |
| F-20 | The API key is one shared, unscoped credential that never expires and can read the whole audit trail and download every original | G | `app.py` `authenticate` L266–277 | E-05 |
| F-21 | Reviewer amount input is forced to 2 decimals and silently rounded (`1.234` → 1.23, `12.345` KWD → 12.34); no ISO 4217 precision; reviewer currency not checked; only USD/INR/EUR/GBP markers, English month names | D | `review.parse_value` L54–58; `edits.MONEY`; `normalize/amounts.py` | D-07 |
| F-22 | The documented RFC 9457 error contract is not kept: validation errors, unknown routes and crashes return FastAPI or plain-text bodies; the UI then shows "Error"; a 422 on sign-in echoes the submitted password back | D | `app.py` `create_app`: one exception handler (Problem) | A-01 |
| F-23 | The fingerprint never records code changes (`__version__` has been 0.1.0 for all 61 commits), so after a fix a re-uploaded document returns the old result | G | `fingerprint.py`; `documind/__init__.py` | C-04 |
| F-24 | Stored originals are never re-hashed when read or served; re-uploading the authentic bytes does not repair a damaged file; only manual `fsck` detects it | G | `storage/blobs.py` `put_bytes` L35–36, `read`; `app.py` `document_file`; `tasks.py` L110 | C-05 |
| F-25 | Migration downgrades silently drop audit content and human corrections (0008 drops `machine_value`, `reviewed_items`, `resolved_discrepancies`; 0003 drops `review_events`) | D | migrations 0003/0004/0008 `downgrade` | B-06 |
| F-26 | The restore drill can pick a half-written `.partial` backup and does not run fsck. On `main` it also does not check the file archive; that check is in PR #3 | D | `scripts/restore_drill.py` `main` | B-08 |
| F-27 | Metrics cannot be scraped in production (`/metrics` needs a session; the key gets 403); no alerting; the worker has no health check; each scrape is O(all history) | G | `app.py` middleware, `/metrics`; `api/metrics.py`; `compose.prod.yaml` | E-06 |
| F-28 | Automatically accepted documents never run through the discrepancy engine, and duplicates from a supplier not yet confirmed are not caught | G | decision at extraction; `reporting.review_state`; `suppliers.apply_memory` | D-09 |
| F-29 | Known, still open: supplier memory loads every confirmed result on every job (about 21 KB each); `page_image_sha256` and `review_status` are not indexed | S | `storage/db.py` `supplier_memory` | earlier remediation report |
| F-30 | Process: `main` has no required checks; PRs #4, #5 and #6 merged within one minute and two intermediate CI runs were cancelled, so only the final state was tested | G | repository settings (branch protection unavailable on a free private repo) | lead auditor |

### P3

| ID | Finding | Type | Location | Source |
|---|---|---|---|---|
| F-31 | A resolution's basis covers only the target value, so it survives changes to the other operands | D | `verification/discrepancies.py` `_field` L550, `_items_unbalanced` L318 | D-04 |
| F-32 | Totals with no stated currency are summed together on the Overview (`$` alone stays unknown) | R | `reporting.money_totals` L96 | D-08 |
| F-33 | Dump and file archive are not one snapshot: a deletion during the backup leaves `missing_blob` after a restore | D | `docker/prod/backup.sh` L14–16 | B-09 |
| F-34 | Deleting a document while a review write is in flight can leave the reviewer's event behind | D | `lifecycle.delete_document` L88–117 | B-10 |
| F-35 | fsck's "stuck" repair is an unguarded UPDATE that can mark a just-finished job failed | D | `lifecycle._repair` L258–267 | B-11 |
| F-36 | Missing CHECK constraints for invariants the code relies on (approved ⇒ succeeded with a result; part/page ranges; action enum; version ≥ 1) | R | `storage/models.py`; migrations | B-12 |
| F-37 | The Audit page filters on `delete`, but deletions are recorded as `document_deleted` | D | `web/static/audit.js` L8 | A-07 (verified) |
| F-38 | Internal exception text (paths, SQL) is shown to API clients and reviewers | D | `tasks.py` L137–145; `_extraction_json` | A-08 |
| F-39 | Review and approval rules live in HTTP route closures; no enforced module boundaries; the API imports the OCR stack | G | `api/app.py`; `config.py` | A-12 |
| F-40 | Frontend: any failed load says "No such extraction"; session expiry does not redirect to sign-in; the live list stops on a 401 | D | `review.js` `load`; `ui.js` `getJSON`; `documents.js` | A-09 |
| F-41 | The row button "Machine values are right" stays enabled while a critical discrepancy is open | D | `verification.js` `itemEditForm` L225–229 | A-10 |
| F-42 | Upload bodies are fully buffered by Starlette before the size limit applies (up to Caddy's 25 MB, in a tmpfs charged to the 1 GB limit) | D | `app.py` `upload`, `_read_limited` | C-07, E-10 |
| F-43 | `fsck` can crash when an upload finishes during the scan (temp file renamed) | D | `lifecycle.fsck` L228–230 | C-06 |
| F-44 | Benchmark reports overstate safety when nothing is accepted (bold "Accepted with a wrong field: 0" over 0 accepted; bootstrap interval collapses); CORD date and number are not scored | D | `evaluation/harness.py`; `stats.bootstrap` | C-08 |
| F-45 | On multi-page documents, a value's evidence does not name its source page | R | `extraction/model.py` `Evidence`; `pipeline/pages.py` `stack` | C-09 |
| F-46 | Security events cannot be attributed: sign-in refusals carry no username, an account lock is not logged, access logs carry no principal | R | `app.py` L301/317; `accounts.py` L149–154 | E-07 |
| F-47 | Uneven container hardening (no `cap_drop` or `pids_limit` on app and llm; llm possibly root); one flat network; secrets in environment variables | R | `compose.prod.yaml` | E-09 |
| F-48 | Docs drift: the API docstring omits the new routes; queue navigation steps to superseded readings; `add_item` returns 201 with no Location header | R | `app.py` docstring; `review.js` L213–219 | A-14 |
| F-49 | Auth-off (development) mode: no Host-header check, so DNS rebinding or cross-site uploads are possible on a 127.0.0.1 instance (production is forced to accounts) | R | `app.py` | A-15 |
| F-50 | No tenant isolation or per-document access control (every reviewer and the key see every document) | G | data model; every read route | E-11 |

## 4. What is verified correct

These held under inspection, and most are covered by tests:
- **Review writes never overwrite machine values.** Corrections sit beside them, removals are marks, and added rows are `a<n>`.
- **Stale writes are rejected on every API review path.** Each path takes a row lock, compares `version`, and runs a version-conditioned UPDATE.
- **Approval is decided on stored data.** It is recomputed inside the locked transaction, and an approved or rejected record cannot be edited through the API.
- **A rule override cannot close a critical discrepancy.** Notes are required for keeping a value, removing a row, overriding and rejecting.
- **Ordinary statements cannot change the audit.** UPDATE and DELETE on `review_events` are refused unless purge is on; deletion leaves a tombstone.
- **Money uses Decimal everywhere except the LLM bridge.** Amounts are stored as strings and the UI does no money arithmetic. Tolerance is 0 for printed amounts.
- **Originals are content-addressed and written atomically,** never updated, and the path regex rejects traversal. ADR-0068 locking holds on every write and removal path.
- **Every extracted value carries page evidence.** Proposer values must be grounded in page words and are reviewed unless the arithmetic confirms them.
- **Authentication fails closed (ADR-0070):**
  - only four public paths;
  - CSRF stopped by an exact Origin match;
  - cookie HttpOnly, SameSite=Strict and Secure;
  - 256-bit session tokens stored hashed, with idle and absolute expiry;
  - roles re-read on every request;
  - constant-time key comparison.
- **There is no HTML injection sink in the web UI,** and the CSP allows no inline script.
- **Hostile-file limits hold:** sandboxed parsing, page and pixel guards, and size limits.
- **The supply chain is pinned:** images by digest, the lockfile with hashes. The app runs as non-root with a read-only filesystem.
- **The migration chain is linear,** 0001→0008 with one head. Train, calibration and test data are separated, and the frozen manifests are pinned by canonical hash (ADR-0071).
