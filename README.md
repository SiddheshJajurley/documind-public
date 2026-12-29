# DocuMind

A local-first system that reads invoices, receipts, credit notes and delivery notes (PDF, scans
and phone photos) and returns typed fields, each linked to its evidence on the page. Arithmetic,
date and tax rules check the values; a calibrated confidence decides what may be accepted
without a person; everything else goes to review. It never invents a missing value. It runs on
one CPU laptop; only optional fine-tuning needs a GPU.

**Start here to learn it:** [docs/KNOWLEDGE.md](docs/KNOWLEDGE.md) (architecture, what was done
and why, with measurements). [docs/SYSTEM_GUIDE.md](docs/SYSTEM_GUIDE.md) follows one document
through the code. Every decision is an ADR: [docs/adr/](docs/adr/README.md).

## Status (2026-12-23)

Production on this laptop runs `fea1579` (PRs #1 to #27, database migration 0010) since
2026-12-23. `verify_prod.py`, `security_check.py` and `doctor` passed after that deployment.

How far each capability goes. **Designed**: a design document or ADR. **Implemented**: the code
exists. **Unit** / **Integration**: tests that exercise it (integration means a real
PostgreSQL, a real OCR engine or a parser child process). **Benchmark**: measured on a frozen
benchmark (numbers in the ADR). **Production**: checked on the running production stack by
`scripts/verify_prod.py` (18 checks over HTTPS) or its runbook. A blank means *no*.

| Capability | Designed | Implemented | Unit | Integration | Benchmark | Production |
|---|---|---|---|---|---|---|
| Safe input: format sniffing, decompression-bomb guard, parsing in a sandbox child process | ADR-0030 | `ingestion`, `sandbox.py` | yes | `test_sandbox.py` (the Linux memory-limit case is skipped on Windows) | | uploads processed under a read-only filesystem |
| PDF text layers, checked against the rendered page before trust | ADR-0004, 0029 | `pdf` | yes | `test_text_layer_trust_ocr.py` | tampered PDFs accepted wrong 40/80 → 0/80 | |
| Pen marks and drawing notes on a PDF send it to review, are outlined on the review page, and must be checked before approval (handwriting is not read) | ADR-0080, 0081 | `pdf.marks`, `review.py`, `web` | yes | `test_verification_api_db.py` | 347 of 348 computer-drawn marks found; no false alarm on accepted PDFs | a marked test invoice went to review; approval refused until checked |
| OCR: Tesseract multi-view consensus, RapidOCR as a second voter | ADR-0023, 0028 | `ocr` | yes | `test_tesseract_engine.py`, `test_rapid_engine.py` | E15, E25 | |
| Phone photos: flattening, readability verdict (accept / review / retake) | ADR-0024, 0056, 0059 | `imaging`, `ocr.readability` | yes | `test_photo_pipeline.py` | bench-wild (ADR-0053, 0063) | |
| Header fields, line items, arithmetic / tax / date rules | ADR-0007, 0025, 0027 | `extraction`, `validation` | yes | through the API tests | bench-v1, bench-real (ADR-0044, 0063) | |
| Document types; multi-page files holding several documents | ADR-0031, 0038, 0039 | `extraction.doctype`, `pipeline` | yes | | bench-v1 (ADR-0040, 0044) | |
| Calibrated field confidence with a proven bar per domain | ADR-0037, 0062 | `calibration` | yes | | bench-real test AUROC 0.955 (ADR-0063) | |
| Two-reader check of OCR'd numbers; supplier memory | ADR-0064 | `extraction.identifiers`, `suppliers.py` | yes | `test_supplier_memory_db.py` | bench-v1 dev 105 → 109 accepted, 0 wrong | deployed; not separately checked |
| Proposers: the small local LLM (fills gaps, never confirms itself) | ADR-0032, 0052 | `proposers`, `llm` | yes (with stand-in models) | | ADR-0032 (E06) | enabled (`DOCUMIND_LLM_MODE=fill`); not checked by verify_prod |
| Proposers: trained LiLT tagger | ADR-0047, 0061, 0067 | `models.tagger` | plumbing only (untrained smoke model) | | | not trained, not deployed |
| HTTP API, PostgreSQL, job queue and worker | ADR-0009–0012 | `api`, `storage`, `jobs` | | `test_api_db.py` | | upload, processing, reading |
| Review: field edits beside the machine's values, approve / reject, append-only audit | ADR-0034 | `review.py`, `api`, `web` | yes | `test_api_db.py`, `test_accounts.py` | | confirm, approve, audit names the account |
| Deletion with a tombstone; retention; `fsck` | ADR-0035 | `storage.lifecycle` | | `test_api_db.py` | | an admin deletes |
| Blob lifecycle under concurrency (per-content lock) | ADR-0068 | `storage.lifecycle`, `storage.db` | | `test_blob_lifecycle_db.py` | | deployed; not separately checked |
| Extraction fingerprint (models and learned files identified, stored per extraction) | ADR-0069 | `fingerprint.py` | `test_fingerprint.py` | `test_fingerprint_db.py` | | deployed; not separately checked |
| German and French invoices (always reviewed) | ADR-0074 | `lexicon`, `extraction` | yes | | public samples (ADR-0074) | deployed; not separately checked |
| Automatic accepts pass the approval checks; failed or stuck documents can be retried | ADR-0075 | `pipeline`, `cli` | yes | yes | | deployed; not separately checked |
| `start`, `doctor`, folder import, learning report | ADR-0077 | `launch.py`, `cli` | yes | | | `doctor` passes; `start` tested against a simulated Docker only |
| Supplier is not the logo or the buyer; LLM amounts must add up | ADR-0078, 0079 | `extraction` | yes | | FATURA train names 464 → 589 of 630, no gain on 10 other layouts; E34 | deployed; not separately checked |
| Accounts, sessions, roles, same-origin writes, API key | ADR-0042 | `accounts.py`, `api` | | `test_accounts.py` | | sign-in, lockout, origin, roles, API key |
| Authentication configuration fails closed; production settings enforced | ADR-0070 | `config.py` | `test_config_auth.py` | `test_accounts.py` | | deployed; not separately checked |
| HTTPS (Caddy, local CA), only Caddy publishes a port, nightly backups | ADR-0042, 0043 | `compose.prod.yaml`, `docker/` | | | | HTTPS and ports checked; restore drill in the runbook |
| Evaluation harness, frozen test splits, safety metrics | ADR-0014, 0037 | `evaluation` | yes | | the benchmarks above | |

What the system does **not** do yet is listed under [Known limitations](#known-limitations).

## Architecture

One repository, one image, two processes (ADR-0001): the **API** (FastAPI) and the **worker**
(Procrastinate on PostgreSQL), sharing a PostgreSQL 18 database and a content-addressed blob
store on disk. In production Caddy terminates HTTPS in front of the API, and a llama.cpp server
runs the small LLM; nothing else is reachable from outside (`compose.prod.yaml`).

```
upload ─► API ─► blob store (by sha256) + documents/extractions rows ─► job queue
                                                                           │
worker ◄───────────────────────────────────────────────────────────────────┘
  read file (sandboxed parser) ─► text layer or OCR (Tesseract views + RapidOCR vote)
  ─► fields, line items ─► rules ─► proposers (LLM / tagger, optional) ─► confidence
  ─► identifier check, supplier memory ─► decision: accept | human_review | retake_photo
  ─► result + page image stored ─► review page (web/) ─► approve / reject (audit trail)
```

**Entry points:** `python -m documind` (`documind/cli.py`): `process FILE`, `eval run`, `worker`,
`api`, `start`, `doctor`, `import FOLDER`, and `admin` (`migrate`, `status`, `fsck`, `requeue`,
`reprocess`, `purge`, `learning-report`, `export-benchmark`, `user add|passwd|list|...`, `delete`). HTTP
routes are listed at the top of `src/documind/api/app.py`.

**Storage lifecycle** (ADR-0035, ADR-0068): files are stored once per sha256. A file is written
in the transaction that commits the row pointing to it, under a PostgreSQL advisory lock for its
hash; it is removed only when, under that lock, no row refers to it. Deletion leaves a tombstone
in the audit trail; `admin fsck --repair` removes orphans a crash left behind.

**Database and migrations:** Alembic, `src/documind/storage/migrations/versions/`: 0001
documents and extractions, 0002 page images, 0003 review, 0004 parts of a file, 0005 accounts,
0006 live-list notifications, 0007 the extraction fingerprint, 0008 reviewed line items,
0009 a review needs a result, 0010 the page-image index. Compose runs them in its `migrate` service before
the API and the worker start (development and production); `admin migrate` runs them by hand.

**Idempotency:** one document per file hash; one extraction per (document, fingerprint, part).
The fingerprint (ADR-0069) changes when the settings, the learned files, the OCR engines or
data, the tagger's files or the LLM's served model change.

**Authentication** (ADR-0042, ADR-0070): `DOCUMIND_AUTH=off` for development (a warning is
logged) or `accounts`; nothing else starts. `DOCUMIND_ENV=production` also requires an https://
public origin, Secure cookies, a non-development database password and a strong API key.
Sessions are random tokens stored as hashes, ending after 30 idle minutes, 12 hours, sign-out, a
password change or disabling the account. Cookies are HttpOnly, SameSite=Strict and Secure by
default. HTTPS is provided by Caddy, not by the application.

**Configuration:** environment variables, all listed in `src/documind/config.py`.

## Run it

**The whole system, for daily use** (HTTPS, accounts, backups). Needs Docker Desktop:

```powershell
uv sync                                          # once
.venv\Scripts\python.exe -m documind start        # start it; the first time it builds it and asks for an admin
.venv\Scripts\python.exe -m documind doctor       # what is wrong, and how to fix it
.venv\Scripts\python.exe -m documind import C:\invoices   # upload a folder
```

A new installation is **lite**: no local LLM. `start --full` adds it (about 0.9 GB more memory;
download the model first with `scripts/fetch_models.py qwen3.5-2b`), `start --lite` removes it.
`start --build` upgrades to the current code, after a backup (ADR-0077).

**For development:**

Run commands with `python -m` (the laptop blocks generated `.exe` launchers).

```powershell
uv sync                                                # once: the app and the dev tools
.venv\Scripts\python.exe -m documind process invoice.pdf --date-order DMY
docker compose -p documind up -d --build                # db, migrations, API (127.0.0.1:8077), worker
curl.exe -F "file=@invoice.pdf" http://127.0.0.1:8077/v1/documents   # 202 + Location
```

OCR needs Tesseract 5.5: installed natively, or the image
`docker build -t documind/tesseract:5.5 -f docker/tesseract.Dockerfile docker`. Always use
`-p documind`: other projects' containers run on this laptop.

**Production** on this laptop (HTTPS, accounts, backups): [docs/runbooks/production.md](docs/runbooks/production.md).

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -m "not engine and not db"   # fast: no OCR engine, no database
.venv\Scripts\python.exe -m pytest                                # everything
.venv\Scripts\python.exe -m ruff check src tests scripts
.venv\Scripts\python.exe -m ruff format --check src tests scripts
```

- Markers: `db` needs the Compose PostgreSQL (tests use their own database, `documind_test`;
  `DOCUMIND_TEST_DATABASE` picks another, e.g. for a second checkout); `engine` needs Tesseract;
  `sandbox` starts parser child processes. A test whose service is missing is skipped, and
  pytest prints the reason for each skip.
- Some unit tests need `var/models` (the smoke tagger) or the downloaded CORD data, and skip
  with a message when they are absent.

## Known limitations

- **Pen marks were tested with real people's pen strokes placed on PDFs by a program**, not with
  invoices somebody marked up. A note written far from any amount or date is missed, unless it was
  added with a PDF reader's drawing tools; so is a short flat dash through one or two digits. Scans and photos are not checked for pen marks. Handwriting is never read (ADR-0080).
- **Receipts read by OCR are always reviewed.** No 0.5% confidence bar can be proven for them
  with the labelled data available (ADR-0066); the tagger cross-fit may change that (ADR-0067).
- **FATURA cannot measure acceptance**: its own printed amounts never add up (ADR-0065).
- **The LiLT tagger is not trained**; its kit is ready (docs/PHASE5_KIT.md).
- **One machine.** PostgreSQL, the blob store and the workers share one laptop's disk; backups
  are on the same disk unless copied elsewhere (runbook).
- **The supplier memory is rebuilt per job** from confirmed extractions (ADR-0064): one query
  that grows with the number of reviewed documents.
- **No accuracy is proven on real customer invoices**: only synthetic and public sets were used.
- **One worker.** Two were faster in a load test, but this laptop is short of memory.
- **No `LICENSE` file** yet, although the licence decision is Apache-2.0 (ADR-0019).

## License

Apache-2.0 (decision M-2, ADR-0019); the dependency, model and dataset licence policy is in
[ADR-0019](docs/adr/0019-project-license-and-dependency-policy.md).
