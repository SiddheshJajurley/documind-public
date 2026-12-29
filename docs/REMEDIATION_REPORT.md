# Engineering remediation report (2026-11-14)

Branch `remediation/reliability` (git worktree `Desktop/documind-remediation`), from `main` at
`0b57078`. Since merged, and deployed on 2026-12-22. Workflow per stage: inspect, reproduce on
`main`, fix, test, run the full suite.

## A. Fix summary

| Issue | Root cause | Files changed | Fix | Test result |
|---|---|---|---|---|
| Blob lifecycle races (upload vs delete, fsck vs upload, fsck vs worker, shared content, refused delete) | Files written and removed outside the transactions that commit or delete the rows; fsck repaired from a stale listing | `storage/db.py`, `storage/lifecycle.py`, `api/app.py`, `jobs/tasks.py` | PostgreSQL advisory lock per content hash; files written in the row's transaction; removed only if unreferenced under the lock (ADR-0068) | 5 of 9 new tests fail on `main`; 9/9 pass, three runs |
| Extraction fingerprint reused results across models | Hash of settings and the OCR setup's name only; tagger path instead of weights; no LLM model, learned files or OCR data | `fingerprint.py` (new), `config.py`, `api/app.py`, `jobs/tasks.py`, `storage/db.py`, `storage/models.py`, migration 0007 | Record of settings, learned-file hashes, OCR versions and data, tagger file hashes, the LLM's served model; stored per extraction (ADR-0069) | Reproduced on `main`; 23 new tests pass |
| A mistyped `DOCUMIND_AUTH` turned sign-in off | `accounts_on = config.auth == "accounts"`; no notion of production | `config.py`, `api/app.py`, `compose.prod.yaml` | Exact values only; `DOCUMIND_ENV=production` enforces the safe settings; API and worker refuse to start (ADR-0070) | Reproduced on `main` (`{"auth": "off"}`); 22 new tests pass |
| Upload did blocking disk and database work on the event loop | `async def` handler calling sync I/O | `api/app.py` | Storage step in `run_in_threadpool` | Covered by the API tests |
| Worker leaked page images of a multi-document file's other parts when the document was deleted mid-job | Only part 0's page image was taken back | `jobs/tasks.py` | Every page image goes through `remove_if_unreferenced` | Covered by the lifecycle tests |
| Integration tests could only use `documind_test` | Database name hard-coded in four modules | 4 test modules | `DOCUMIND_TEST_DATABASE` (default unchanged) | Used for every run in this report |
| README out of date | Last updated 2026-10-22 | `README.md`, ADR-0068–0070, `KNOWLEDGE.md` | Rewritten from code, tests, benchmarks and production checks | — |

## B. Code changes

- `src/documind/storage/db.py`: `lock_content` (advisory lock), `blob_referenced`; the fingerprint
  record stored by `get_or_create_extraction`, `finish`, `save_part`.
- `src/documind/storage/lifecycle.py`: `store_original`, `remove_if_unreferenced`; deletion, fsck
  repair through them; `Deleted.blobs_failed`; fsck tolerates files deleted mid-scan.
- `src/documind/api/app.py`: upload through `store_original`, off the event loop, storing the
  fingerprint record; `config.check()` and an auth-off warning in `create_app`.
- `src/documind/jobs/tasks.py`: page images stored under their locks inside the result
  transaction; discarded results take back all page images; the worker's own fingerprint stored,
  a difference logged; `reprocess` computes the fingerprint once.
- `src/documind/fingerprint.py` (new): the fingerprint record and its cached artifact hashes.
- `src/documind/config.py`: `fingerprint()`, `config_sha256` from it; `check()`, `ConfigError`,
  `DOCUMIND_ENV`.
- `src/documind/storage/models.py`, `migrations/versions/0007_extraction_fingerprint.py`:
  `extractions.fingerprint` (JSONB, nullable).
- `compose.prod.yaml`: `DOCUMIND_ENV: production`.
- Tests: `tests/integration/test_accounts.py`, `test_api_db.py`, `test_supplier_memory_db.py`
  (configurable test database; four session tests in `test_accounts.py`).
- Docs: `README.md`, `docs/adr/0068…0070`, `docs/adr/README.md`, `docs/KNOWLEDGE.md`, this file.

## C. Regression tests

| Test | Protects against |
|---|---|
| `test_blob_lifecycle_db.py::test_an_upload_racing_a_deletion_of_the_same_file_keeps_its_file` | A new row pointing to a file a concurrent deletion removed |
| `…::test_fsck_repair_never_deletes_a_file_an_upload_is_committing` | fsck deleting an upload's file before its row commits |
| `…::test_fsck_repair_never_deletes_a_page_image_the_worker_is_committing` | fsck deleting a page image before the result commits |
| `…::test_a_file_another_row_still_uses_is_never_deleted` | Deleting a document whose bytes are another extraction's page image |
| `…::test_deleting_one_of_two_documents_sharing_a_page_image_keeps_it` | Shared page images removed too early, or never |
| `…::test_a_failed_transaction_after_the_file_is_written_leaves_only_an_orphan` | A dangling row after a failed transaction; orphan not repaired |
| `…::test_a_file_that_cannot_be_deleted_does_not_undo_the_deletion` | An error escaping after the rows were deleted |
| `…::test_deleting_twice_is_harmless` | Non-idempotent deletion |
| `…::test_a_crash_between_the_commit_and_the_file_removal_is_repaired_by_fsck` | Interruption mid-deletion |
| `tests/unit/test_fingerprint.py` (18) | Same setup, same hash; tagger weights, tokenizer, Tesseract data/version, RapidOCR version, OCR setup, learned files, output settings and the LLM's served model change it; moving a tagger, unused tagger paths, database URL, blob dir, keys, auth and LLM-off do not; an unanswered LLM is never matched; large files hashed once |
| `tests/integration/test_fingerprint_db.py` (5) | Migration down/up; record stored; reuse only with the same setup; old rows readable; the worker's record and warning |
| `tests/unit/test_config_auth.py` (18) | Unknown auth modes and environments; accounts without an origin; each production rule; a config forced past the check; `from_env`; the worker refusing to start |
| `test_accounts.py`: replayed token after sign-out, forged token, absolute expiry, every protected route anonymous | Sessions trusted after they should end |

## D. Test report

Commands (PowerShell form; this run used the main checkout's venv with the worktree's `src`
first on `PYTHONPATH`, and `DOCUMIND_TEST_DATABASE=documind_baseline_test`):

```
python -m pytest -q -rs tests --junitxml=var/logs/final.xml
python -m ruff check src tests scripts
python -m ruff format --check src tests scripts
```

| Run | Commit | Result |
|---|---|---|
| Baseline | `main` 0b57078 | 617 passed, 1 skipped, 0 failed (8 min 57 s) |
| After stage 2 | 526cf0c | 626 passed, 1 skipped |
| After stage 3 | 28f3971 | 649 passed, 1 skipped |
| After stage 4 | b840831 | 671 passed, 1 skipped |
| **Final** | **ceb0331** | **671 passed, 1 skipped, 0 failed** (4 min 53 s) |

| Test category | Executed | Passed | Failed | Skipped | Blocker |
|---|---:|---:|---:|---:|---|
| Unit (`tests/unit`) | 596 | 596 | 0 | 0 | — |
| Integration (`tests/integration`) | 75 | 75 | 0 | 1 | `test_sandbox.py:51`: RLIMIT_AS exists only on Linux |
| Database (marker `db`, real PostgreSQL 18) | 56 | 56 | 0 | 0 | — |
| API (TestClient against real PostgreSQL) | 55 | 55 | 0 | 0 | — |
| OCR (marker `engine`, real Tesseract 5.5 and RapidOCR) | 15 | 15 | 0 | 0 | — |
| Static analysis (ruff 0.17.1 check and format) | 2 | 2 | 0 | 0 | — |

Categories overlap (Database and API tests are integration tests). The previous audit's
blockers (missing `psycopg`, `pyarrow`, ruff) were that environment's: all three are declared
(`psycopg` in the project's dependencies, `pyarrow` and ruff in the `dev` group that `uv sync`
installs) and present here. Not covered by this suite: the production stack itself
(`scripts/verify_prod.py` was not run: nothing was deployed), the LLM server (only stand-in
models), the trained tagger (none exists).

## E. Remaining risks

- **Nothing here protects production yet**: the branch is not merged or deployed.
- **Migration 0007 revises 0005**; the uncommitted live-list migration 0006 also does. Whoever
  merges second changes 0007's `down_revision` to "0006", or `alembic upgrade` sees two heads.
- **`api/app.py` and `tests/integration/test_api_db.py` are also modified, uncommitted, in the main
  checkout** (the live-list work): merging needs care.
- **Upgrade effect**: old extractions are keyed by the old hash, so files uploaded again are
  processed once more (necessary; documented in ADR-0069).
- **The LLM's identity** is what its server reports; a model file swapped for one with the same
  name, size and parameter count would not be seen.
- **The supplier memory loads every confirmed result per job** (about 21 KB each, measured): about
  21 MB per job at 1,000 reviewed documents.
- **No index on `extractions.page_image_sha256` or `review_status`**: reference checks and the
  memory query scan the table.
- **`docker image inspect` probes have no timeout** (`ocr/tesseract.py` autodetect,
  `fingerprint.tesseract_identity` has one): a hung Docker daemon can stall start-up. Low.
- **The race tests rely on a 3-second window**; on a much slower machine a competitor might not
  finish in time on the unprotected path, which would make a reproduction pass, never a fix fail.
- **Five commits on `main` (2f08ddb … 0b57078) carry a "Co-Authored-By: Claude" line**, against the
  owner's saved preference; history was not rewritten.

## F. Git status

- Branch `remediation/reliability` in worktree `Desktop\documind-remediation`.
- Commits: 526cf0c (blob lifecycle), 28f3971 (fingerprint), b840831 (auth configuration),
  ceb0331 (docs), and this report.
- New files: `src/documind/fingerprint.py`, migration 0007, `tests/integration/test_blob_lifecycle_db.py`,
  `tests/integration/test_fingerprint_db.py`, `tests/unit/test_fingerprint.py`,
  `tests/unit/test_config_auth.py`, ADR-0068–0070, this report.
- `main` untouched: `main` = `origin/main` = 0b57078. The main checkout's uncommitted live-list
  work was not touched. No branch switched in the shared folder.

## G. Next three priorities

1. **Merge and deploy**, after the live-list work is committed: re-parent migration 0007 on 0006,
   merge, build from a clean `git archive`, back up, tag the rollback image, `up -d`, run
   `verify_prod.py` and `fsck`. Until then none of these fixes protect production.
2. **Make the supplier memory query bounded**: select only the JSON paths it needs (supplier,
   number, type, the reviewed values) instead of whole results, and add indexes on
   `extractions(review_status)` and `extractions(page_image_sha256)` in one migration.
3. **Extend `verify_prod.py`** to the parts production runs but never checks: the LLM proposer
   (enabled in fill mode), the stored fingerprint record, a clean `fsck`, and that a wrong
   `DOCUMIND_AUTH` stops the stack.
