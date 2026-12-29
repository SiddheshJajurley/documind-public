# DocuMind: architecture proposal

| | |
|---|---|
| **Status** | Proposal for review. No application code exists yet, and none will be written until you approve this. |
| **Date** | 2026-10-21 |
| **Scope** | Invoices, receipts and purchase orders from digital PDFs, scanned PDFs, JPG and PNG |
| **Companion files** | [RESEARCH_NOTES.md](RESEARCH_NOTES.md) (verified facts, each with a source ID such as `OCR-6`) · [adr/](adr/README.md) (one decision per file) |

## How to read the labels in this document

Every claim about a tool, model or dataset carries one of these labels. Where a claim has none, it
is ordinary design reasoning.

| Label | Meaning |
|---|---|
| **[V: OCR-6]** | **Verified** on 2026-10-21 from a primary source (official repository, PyPI, model card, documentation or paper). `OCR-6` is the source ID in [RESEARCH_NOTES.md](RESEARCH_NOTES.md). Papers use `PAP-` IDs. |
| **[R]** | **Recommendation**: my judgment, open to your review. |
| **[A]** | **Assumption** that has not been checked. Section M lists each one with how to check it. |
| **[E]** | **Estimate**, with the arithmetic shown. Estimates are planning numbers, not measurements, and each one names the measurement that replaces it. |

No benchmark score in this document comes from me. Where a decision depends on accuracy, the
proposal defines the experiment that will measure it on *our* data.

## Contents

- [A. Problem definition and non-goals](#a-problem-definition-and-non-goals)
- [B. High-level architecture](#b-high-level-architecture)
- [C. Component table](#c-component-table)
- [D. Repository structure](#d-repository-structure)
- [E. Data models and API contracts](#e-data-models-and-api-contracts)
- [F. Walkthrough: one scanned invoice](#f-walkthrough-one-scanned-invoice)
- [G. Pipeline alternatives and the recommended baseline](#g-pipeline-alternatives-and-the-recommended-baseline)
- [H. Risk register](#h-risk-register)
- [I. Testing and evaluation strategy](#i-testing-and-evaluation-strategy)
- [J. Phased roadmap](#j-phased-roadmap)
- [K. Architecture decision records](#k-architecture-decision-records)
- [L. Learning map](#l-learning-map)
- [M. Assumptions, open questions and decisions needing approval](#m-assumptions-open-questions-and-decisions-needing-approval)
- [The five highest-risk decisions and how to test each one cheaply](#the-five-highest-risk-decisions-and-how-to-test-each-one-cheaply)

---

## A. Problem definition and non-goals

### A.1 Problem

Given a PDF, JPG or PNG of an invoice, receipt or purchase order, DocuMind produces a **typed,
versioned JSON record**. In that record:

1. Every field is in exactly one **value status**:
   - `extracted`: read from the document, with evidence.
   - `inferred`: computed by a named, deterministic rule from other fields. The rule and its inputs
     are recorded.
   - `missing`: searched for and not found. The value is `null`.
   - `conflict`: two or more incompatible candidates, and no deterministic rule could choose
     between them. The value is `null` and all candidates are listed.
2. Every field has a separate **review state**: `not_required`, `required`, `confirmed` or
   `corrected`. "Requires review" is a property of any status. For example, an `extracted` value
   whose characters were repaired can still need review.
3. Every `extracted` value links to **evidence**: document, page, region, the OCR text that
   supports it, the OCR engine's confidence, and the extractor and model version that produced it.
4. Deterministic **business rules** (arithmetic, dates, identifiers, required fields) are checked
   and their results are stored next to the fields they involve.
5. Documents that cannot be processed confidently go to a **human review queue**. Corrections are
   stored as append-only events, so the machine output and every human change remain auditable.

The core guarantee is this: **the system never fills a field with a value it did not read or
compute by a documented rule, and it never hides a conflict by picking one value silently.** That
guarantee is enforced in deterministic code (the resolver and the review policy), not entrusted
to any model.

### A.2 What "working" means

Success is defined by metrics on a fixed, held-out test set (section I), not by the pipeline
running. The three headline metrics are:

- **Silent-error rate**: the share of auto-accepted documents with at least one wrong required
  field. This is the safety metric, and the target is as close to zero as the data can show.
- **Straight-through rate**: the share of documents auto-accepted with every required field correct.
- **Review rate**: the share of documents sent to a human.

The first two trade against the third. Section I explains how thresholds move along that curve
and why a small test set limits what we can claim.

### A.3 Non-goals for versions 1.x [R]

| Non-goal | Why it is excluded now | When to revisit |
|---|---|---|
| General document conversion (any PDF to Markdown) | Docling and similar tools already do this. Our value is validated, evidenced fields. | Never, as a core goal |
| Handwriting recognition | Needs different models and data. Handwritten notes are flagged, not read. | Phase 6, if real documents need it |
| Scripts other than Latin; languages other than English for keyword rules | Rules and benchmark labels are English. Number and date formats from European locales *are* in scope. | Phase 6 |
| Splitting one PDF that contains several invoices | It is detected and flagged (`possible_multiple_documents`), not split. | Phase 6 |
| Dewarping curved phone photos | Flat scans and flat photos come first. Severe warping is flagged as low quality. | Phase 2 experiment, if the benchmark shows a need |
| Posting to ERP or accounting systems; payments; three-way PO matching | This is an extraction platform, not an accounts-payable product. | PO matching: Phase 6 |
| Fraud or tampering detection | It is a separate research problem with its own evaluation. | Out of scope |
| Multi-tenant SaaS, user accounts, role-based access | Single user, local deployment. A static API key protects the API. | Phase 6 deployment |
| Microservices, Kubernetes, Redis | Nothing in the requirements needs them (section 7 and ADR-0001). | When a stated trigger in an ADR fires |
| Real-time latency targets | Batch processing; seconds to minutes per document is acceptable. | When a use case needs it |
| A compliance certification (GDPR, SOC 2) | Privacy controls are designed in (section E.6), but certification is a process, not code. | Out of scope |
| Requiring any paid API | The basic pipeline runs fully offline. External APIs are optional adapters. | Never |
| Fine-tuning before a working system exists | Fine-tuning is Phase 5 and optional. | — |

### A.4 Facts about your hardware, and what they change

These facts were checked on the development laptop on 2026-10-21 (by the MiniRewrite setup
session). They differ from the environment described in the spec in one important way.

| Item | Development laptop (this machine) | Training laptop |
|---|---|---|
| CPU / GPU | i5-1335U, Intel UHD graphics, **no NVIDIA GPU** | RTX 4060, 8 GB VRAM |
| RAM | 15.6 GB | 16 GB |
| OS | Windows 11 | Not yet recorded |
| Python | 3.12.10 | Not yet recorded |
| WSL2 / Docker | **Not checked** [A] | **Not checked** [A] |
| Note | `.venv\Scripts\*.exe` launchers are blocked ("Access is denied"). `python -m pytest` works. | — |

**Consequence [R]:** the basic pipeline must run on CPU only, on the development laptop, and the
GPU is an optional accelerator used on the training laptop. Every component therefore has a CPU
path, and GPU-only models are optional adapters. This is the most important constraint in the
proposal. It rules out any design in which a vision-language model is on the critical path.

---

## B. High-level architecture

DocuMind is a **modular monolith**: one Python package, deployed as two processes from the same
code and the same container image.

- The **API process** accepts uploads, serves results and handles review.
- The **worker process** runs the pipeline.

They coordinate only through PostgreSQL (data plus a job queue) and a blob store on the local
filesystem. There is no message broker.

In the diagram, green boxes are **deterministic** (same input and config give the same output) and
orange dashed boxes are **probabilistic** (model inference whose output can be wrong in ways the
code cannot rule out).

```mermaid
flowchart TB
  subgraph clients["Clients"]
    cli["CLI: documind process / batch / eval"]
    http["HTTP client"]
    ui["Review UI (server-rendered pages)"]
  end

  subgraph apiproc["API process (FastAPI)"]
    ingest["1. Ingestion and file validation"]
    query["Results, export, audit queries"]
    review["11. Review and corrections"]
  end

  subgraph workerproc["Worker process (same package)"]
    inspect["2. PDF inspection and page rendering"]
    proute["3a. Page routing: text layer, OCR, or blank"]
    textlayer["2b. Text-layer extraction with character boxes"]
    pre["4. Image preprocessing"]
    ocr["5. OCR engine adapter"]
    ir["Canonical document content (IR)"]
    layout["6. Layout, reading order, tables"]
    droute["3b. Document-type routing"]
    extract["7a. Field extractors produce candidates"]
    resolve["7b. Normalization and resolution"]
    evidence["8. Evidence linking"]
    validate["10. Business-rule validation"]
    confidence["9. Confidence and review policy"]
  end

  db[("PostgreSQL: documents, runs, extractions, jobs, corrections, audit")]
  blobs[("Blob store on local disk: originals, renders, intermediate JSON")]
  models[("Model cache with pinned revisions")]
  evalh["15. Evaluation harness (offline): benchmark manifests, metrics, reports"]
  obs["14. Logs, metrics, version tracking (cross-cutting)"]

  cli --> ingest
  http --> ingest
  ui --> review
  ui --> query
  ingest -->|"original bytes, keyed by sha256"| blobs
  ingest -->|"document row and job, in one transaction"| db
  db -->|"worker claims job"| inspect
  inspect --> proute
  proute -->|"reliable text layer"| textlayer
  proute -->|"scanned or image page"| pre
  pre --> ocr
  textlayer --> ir
  ocr --> ir
  ir --> layout --> droute --> extract --> resolve --> evidence --> validate --> confidence
  confidence -->|"extraction run, review task"| db
  inspect -.->|"page renders"| blobs
  ocr -.->|"OCR JSON"| blobs
  ocr -.-> models
  layout -.-> models
  review -->|"append-only corrections"| db
  query --> db
  evalh -.->|"imports the pipeline as a library"| inspect

  classDef det fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20;
  classDef prob fill:#fff3e0,stroke:#e65100,color:#bf360c,stroke-dasharray: 5 3;
  class ingest,query,review,inspect,proute,textlayer,pre,ir,resolve,evidence,validate det;
  class ocr,layout,droute,extract,confidence prob;
```

### B.1 Why the pipeline is shaped this way

1. **One canonical intermediate representation (IR).** The text layer of a digital PDF and the
   output of any OCR engine are both converted into the same structure: pages, tokens, lines,
   blocks and tables, with normalized boxes. Everything downstream reads only the IR. That is what
   makes OCR engines swappable: a new engine needs one adapter, and nothing else changes
   ([ADR-0003](adr/0003-canonical-ir-and-coordinates.md)).
2. **Extractors propose; deterministic code decides.** Rule extractors, an optional LLM and a
   later fine-tuned model all produce *candidates* in the same format. The resolver, evidence
   linker, validator and review policy are deterministic and shared. Swapping an extractor cannot
   weaken the "never invent" guarantee, because that guarantee does not live in the extractor
   ([ADR-0007](adr/0007-candidates-resolver-extraction.md)).
3. **Digital text is preferred to OCR.** A digital PDF's text layer is exact (when it is not
   corrupt), so OCR runs only on pages that need it. Page routing decides per page, because one
   PDF can mix both.
4. **Confidence is computed after validation.** Whether an arithmetic check passed is one of the
   strongest signals that a field is correct, so field confidence is computed last
   (section E.3).
5. **The probabilistic parts are visible.** Five boxes are orange: OCR, layout, document-type
   routing, extraction and confidence scoring. Every orange box has a detection mechanism
   downstream (section C, "failure modes"), and each has its own metric (section I).

### B.2 Processing states

```mermaid
stateDiagram-v2
  [*] --> received: upload accepted
  received --> rejected: file fails validation (no job created)
  received --> queued: job created
  queued --> processing: worker claims job
  processing --> completed: all pages processed
  processing --> partially_completed: some pages failed
  processing --> failed: unrecoverable error
  processing --> queued: transient error, retry with backoff
  completed --> [*]
  partially_completed --> [*]
  failed --> queued: manual reprocess
```

Review state is tracked separately from processing state, because a `completed` document can still
need a human:

```mermaid
stateDiagram-v2
  [*] --> not_required: policy auto-accepts
  [*] --> pending: policy sends to review
  pending --> in_review: reviewer opens it
  in_review --> approved: reviewer confirms or corrects fields
  in_review --> rejected: not a supported document, or unreadable
  approved --> pending: reprocessing produced a new run
```

---

## C. Component table

**D/P** marks a component as deterministic or probabilistic. "Tests" names the tests that matter
most for that component; the full strategy is in section I.

| # | Component | D/P | Responsibility | Inputs | Outputs | Depends on | Failure modes, and how they are detected | Key tests |
|---|---|---|---|---|---|---|---|---|
| 1 | Ingestion and file validation | D | Accept a file, check it is safe and supported, store it once, create a job | Upload bytes, filename, optional `Idempotency-Key`, optional document-type hint | `Document` row, blob with sha256 key, queued job; or an RFC 9457 error | Blob store, DB, file-signature check, size limits | Oversized file → 413. Wrong signature → 415. Corrupt file → 422 after a sandboxed open. Duplicate → returns the existing document. Blob written but DB commit failed → orphan blob, removed by the consistency check. | Signature table tests; limit tests; malformed-file corpus; idempotency (same key twice gives one document); orphan cleanup |
| 2 | PDF inspection and page rendering | D | Count pages; detect encryption; measure each page's text layer; render pages to images | Original blob | `Page` rows (size, rotation, text-layer stats); page images | PDF library ([ADR-0004](adr/0004-pdf-library.md)) | Encrypted → `failed: pdf_encrypted`. Page-count limit exceeded → rejected. Renderer hangs or crashes on a hostile file → subprocess timeout, `failed: render_timeout`. Garbage text layer (fonts without Unicode mapping) → page routed to OCR. | Golden tests on generated PDFs (text, scanned, mixed, rotated `/Rotate`); timeout test with a pathological file; render DPI cap |
| 2b | Text-layer extraction | D | Read characters and their boxes from digital pages; group them into words and lines | Digital page | IR tokens with `source="text_layer"`, `confidence=null` | PDF library | Text hidden under images, white text, or invisible scanner-OCR text (render mode 3) → flagged and compared against OCR on a sample of pages | Fixture PDFs with known words and boxes; ligatures; rotated text |
| 3a | Page routing | D (heuristics) | Decide per page: text layer, OCR, or blank | Page stats and image | Route plus reason code | 2, 4 | Wrong route → a digital page gets OCR'd (slower, rarely worse), or a garbage text layer is trusted (caught by the text-quality check and by validation failures) | Table-driven tests over page-stat cases |
| 3b | Document-type routing | P (rules first, then a classifier) | Classify as invoice, receipt, purchase order, or unknown | IR text and layout | Type, score, reason | IR | Misclassified → wrong schema. Detected by low score and by required-field failures. `unknown` → review. | Confusion matrix on the benchmark; keyword-rule unit tests |
| 4 | Image preprocessing | D (given parameters) | Fix EXIF orientation; detect 0/90/180/270 rotation; deskew; denoise; enhance contrast; record every transform | Page image | Preprocessed image plus a list of operations with parameters, measured values and transform matrices | OpenCV, Pillow; optional orientation model | Over-processing removes decimal points or thin strokes (measured by ablation, section I.5). Wrong 180° decision (caught by mean OCR confidence and a re-try at 180°). | Synthetic round trip: rotate and skew a known page, correct it, compare boxes (IoU); per-operation unit tests; ablation runs |
| 5 | OCR engine adapter | P | Detect and recognize text; return tokens with boxes and engine confidence | Preprocessed image, OCR options (languages) | IR tokens with `source="ocr"`, engine name, version and model IDs | Engine ([ADR-0005](adr/0005-ocr-engine-strategy.md)) | Misread characters (0/O, 1/l/I, 5/S, 8/3, `,`/`.`); missed text; split or merged words; out-of-memory on huge images. Detected by format checks, validation rules, low engine confidence, and the CER benchmark. | **Adapter conformance suite** that every engine must pass; CER/WER on the OCR benchmark |
| 6 | Layout, reading order, tables | P (heuristics first, model optional) | Group tokens into lines and blocks; order blocks; find line-item tables and their cells | IR tokens, page image | IR blocks, reading order, `Table` with cells | Heuristics; optional Docling or table model ([ADR-0006](adr/0006-layout-and-tables.md)) | Merged columns; header row not found; multi-page table split; wrapped descriptions treated as new rows. Detected by line-item arithmetic and by the row-count consistency check. | Line-item P/R/F1 and GriTS on the benchmark; unit tests on synthetic tables with known cells |
| 7a | Field extractors | P | Propose candidate values for schema fields, with the tokens they came from | IR, schema ID | `Candidate` list | Rule library; optional LLM adapter; optional fine-tuned model ([ADR-0007](adr/0007-candidates-resolver-extraction.md), [ADR-0016](adr/0016-local-llm-runtime.md)) | Wrong field (PO number taken as invoice number); a value with no source (LLM hallucination, caught by evidence linking); missed field | Per-field P/R/F1; template-held-out split (section I.3) |
| 7b | Normalization and resolution | D | Parse values into types; repair known OCR confusions where a format allows; group candidates; select one or declare a conflict; apply documented inference rules | Candidates, locale hints | Typed `Field` values with status, normalization log, candidate list | Type parsers ([ADR-0013](adr/0013-schema-versioning-and-value-types.md)) | Ambiguous date order (03/04) → resolved only by a recorded rule, otherwise `conflict`. Ambiguous decimal separator → same. | Property-based tests for parsers (round trips, never raises on any string); table tests for every date and amount format |
| 8 | Evidence linking | D | Attach located regions to every value; find the source tokens for values whose extractor did not give them (for example LLM output) | Fields, IR | Evidence lists; `localization` of `located`, `partial` or `unlocated` | IR | Value occurs several times on the page (ambiguous grounding); value cannot be found (likely hallucination, so review is required) | Oracle test: link gold values and measure localization accuracy (section I.2) |
| 9 | Confidence and review policy | P (calibrated score) + D (policy) | Compute field confidence from features; decide auto-accept or review; record reason codes | Fields, evidence, validation results, page-quality signals | Field confidences; review decision with reasons | Calibrator fitted on the dev split ([ADR-0008](adr/0008-confidence-and-review-policy.md)) | Over-confidence on new layouts (measured by ECE per template group); thresholds tuned on test data (prevented by the fixed split) | Reliability diagrams; risk-coverage curves; policy unit tests (each reason code fires) |
| 10 | Business-rule validation | D | Check arithmetic, dates, identifiers, currency, required fields and cross-page consistency | Typed fields | `ValidationResult` per rule: `pass`, `fail`, `not_applicable` or `unable_to_evaluate` | Rule registry | A rule too strict (false alarms) or too loose (misses errors). Both are measured by the validation detection rate (section I.2). | One test per rule, including tolerance edges; error-injection tests |
| 11 | Review queue and corrections | D | List documents needing review; show page images with evidence boxes; accept confirmations and corrections with optimistic locking | Review tasks, corrections | Correction events, updated review state, audit events | DB, blob store, review UI ([ADR-0015](adr/0015-review-ui.md)) | Two reviewers edit the same field → 409 conflict. A correction to a stale run → rejected. | API tests; concurrency test; audit completeness |
| 12 | Persistence, audit, export | D | Store documents, runs, extractions, corrections and audit events; export effective values | All of the above | DB rows; JSONL/CSV exports | PostgreSQL, Alembic, blob store ([ADR-0009](adr/0009-database-postgresql.md), [ADR-0011](adr/0011-blob-storage.md)) | Migration fails part-way (each migration is transactional in PostgreSQL); blob and DB disagree (consistency checker) | Migration up/down tests on an empty and a seeded database; export round trip; consistency-checker tests |
| 13 | Batch processing and jobs | D | Queue, claim, retry, time out and resume jobs; batch CLI | Jobs | Stage records and status | PostgreSQL-backed queue ([ADR-0010](adr/0010-job-queue.md)) | Worker crash mid-job → job is retried and completed stages are reused from cache. Poison file → attempts are capped and the job is marked `failed`. | Kill-the-worker test; retry and backoff tests; idempotent stage re-run |
| 14 | Logging, metrics, version tracking | D | Structured JSON logs with request and job IDs; metrics; the component versions of every run | Every component | Logs, `/metrics`, `pipeline_runs.components` | structlog, Prometheus client ([ADR-0017](adr/0017-observability.md)) | Personal data leaking into logs (redaction tests); missing versions (a run is refused without them) | Log-redaction test; version-presence test |
| 15 | Evaluation and regression | D (harness) | Run suites on fixed splits; compute metrics with confidence intervals; compare runs; gate CI | Dataset manifests, gold labels, pipeline config | Metric reports (JSON and Markdown), per-document error tables | Pipeline library ([ADR-0014](adr/0014-evaluation-harness.md)) | Leakage between splits (manifest checks); silently changed test set (hash check) | Metric unit tests against hand-computed examples; split-integrity tests |

---

## D. Repository structure

This is the target layout after Phase 4 [R]. Phase 1 creates only the parts it uses. The proposed
location is the separate repository at `Desktop\documind` (decision M-1,
approved 2026-10-21); paths below are relative to that repository's
root.

```text
documind/
├── README.md
├── pyproject.toml                  # uv project; extras: cpu | cuda (torch), ocr-rapid, ocr-doctr, docling, llm
├── uv.lock
├── .python-version                 # 3.12
├── .env.example                    # every setting, with safe defaults; real .env is gitignored
├── compose.yaml                    # db, api, worker; optional profiles: llm, gpu
├── docker/
│   ├── app.Dockerfile              # one image for api and worker (different command)
│   └── worker-gpu.Dockerfile       # Phase 5+, CUDA base image
├── alembic.ini
├── migrations/                     # Alembic environment and versioned migrations
│   ├── env.py
│   └── versions/
├── src/documind/
│   ├── config.py                   # pydantic-settings: one Settings object, hashed per run
│   ├── domain/                     # pure types, no I/O: the shared vocabulary
│   │   ├── geometry.py             # BBox, Polygon, Affine, coordinate frames
│   │   ├── content.py              # IR: DocumentContent, Page, Token, Line, Block, Table, Cell
│   │   ├── evidence.py             # Evidence, Candidate, Localization
│   │   ├── fields.py               # Field[T], ValueStatus, ReviewState, reason codes
│   │   └── values.py               # Money, Quantity, Percentage, ISO dates, currency codes
│   ├── schemas/                    # versioned extraction contracts (Pydantic)
│   │   ├── common.py               # Party, Address, TaxLine, ValidationResult, Provenance
│   │   ├── invoice_v1.py
│   │   ├── receipt_v1.py
│   │   └── purchase_order_v1.py
│   ├── ingestion/                  # limits, signature sniffing, hashing, sandboxed open
│   ├── pdf/                        # inspection, text layer, rendering (behind a small interface)
│   ├── imaging/                    # orientation, deskew, denoise, contrast; each a pure function
│   ├── ocr/                        # base.py (protocol) + one module per engine adapter
│   ├── layout/                     # base.py, geometric.py (lines, XY-cut), docling_adapter.py
│   ├── tables/                     # line-item table detection and cell assignment
│   ├── routing/                    # page routing and document-type classification
│   ├── extraction/
│   │   ├── base.py                 # FieldExtractor protocol
│   │   ├── rules/                  # label-proximity and pattern extractors, one module per field group
│   │   ├── llm/                    # optional: schema-constrained LLM candidate generator
│   │   └── resolver.py             # candidates → fields; conflicts; inference rules
│   ├── normalize/                  # amounts, dates, IDs, currency, OCR-confusion repair
│   ├── evidence/                   # grounding values to tokens; region union
│   ├── validation/                 # engine.py + rules/ (arithmetic, dates, ids, required, consistency)
│   ├── confidence/                 # features, calibrators, review policy
│   ├── pipeline/                   # stage graph, stage cache, PipelineRun records
│   ├── review/                     # review tasks and the corrections service
│   ├── storage/                    # BlobStore, SQLAlchemy models, repositories
│   ├── jobs/                       # queue integration, task definitions, worker entry point
│   ├── api/                        # FastAPI app, routers, RFC 9457 problem responses
│   ├── web/                        # review UI: Jinja templates and a little JavaScript
│   ├── export/                     # JSON, JSONL, CSV exporters
│   ├── evaluation/                 # metrics, matching (Hungarian), runner, reports, comparison
│   ├── observability/              # logging setup, redaction, metrics, request and job IDs
│   └── cli.py                      # documind process | batch | eval | admin
├── eval/                           # evaluation data DEFINITIONS (no documents committed)
│   ├── datasets/<name>/dataset.yaml  # source URL, license, version, archive sha256, conversion script
│   ├── manifests/<name>.jsonl      # one line per document: id, sha256, split, group, type, degradations
│   ├── suites/                     # smoke.yaml (CI), bench-v0-dev.yaml, bench-v0-test.yaml (frozen)
│   ├── baselines/                  # committed metric snapshots that regressions are compared to
│   └── LABELING_GUIDE.md           # how gold labels and boxes are drawn; ambiguous cases
├── experiments/                    # one folder per experiment: question, config, results, conclusion
│   └── E01-ocr-engine-bakeoff/
├── scripts/                        # download and convert datasets; synthetic invoice generator; benchmarks
├── tests/
│   ├── unit/                       # pure functions: parsers, rules, geometry, metrics
│   ├── conformance/                # shared suites every OCR engine and extractor adapter must pass
│   ├── contract/                   # JSON Schema snapshots of the public API and extraction schemas
│   ├── integration/                # DB, migrations, blob store, real engines (marked)
│   ├── e2e/                        # upload → job → result through the API, against compose services
│   └── fixtures/                   # tiny SYNTHETIC documents only, produced by scripts/
├── docs/
│   ├── ARCHITECTURE_PROPOSAL.md
│   ├── RESEARCH_NOTES.md
│   ├── adr/
│   ├── LEARNING_LOG.md             # Phase 1+
│   └── runbooks/                   # Phase 4+: backup, restore, deletion, reprocessing
└── var/                            # gitignored: storage/, models/, eval-cache/, runs/
```

Why some of these choices [R]:

- **`domain/` has no dependencies.** It holds only types and pure functions, so every other
  package can import it without import cycles, and it can be tested without a database or a
  model.
- **`eval/` is separate from `src/documind/evaluation/`.** Metric *code* is part of the package,
  so tests and the CLI can import it. Benchmark *definitions* are data: they change on a
  different schedule and are reviewed differently.
- **Test markers.** `pytest -m "not slow and not gpu and not engine"` must run in under a minute on
  the development laptop. Engine-dependent tests are marked, so a missing Tesseract binary skips
  them instead of failing them.
- **No real documents in Git.** Only synthetic fixtures may be committed. A pre-commit check
  rejects PDF and image files outside `tests/fixtures/`.

---

## E. Data models and API contracts

### E.1 The canonical intermediate representation (IR)

This is the internal structure that every engine adapter produces and every downstream component
reads. These are interface sketches for review, not implementation.

```python
# domain/geometry.py
class BBox(BaseModel):            # normalized to the page: 0 ≤ x0 < x1 ≤ 1, 0 ≤ y0 < y1 ≤ 1
    x0: float; y0: float; x1: float; y1: float   # origin top-left, in the UPRIGHT page frame

# domain/content.py
class Token(BaseModel):
    id: str                       # "p1-t57": stable within a pipeline run
    text: str                     # exactly as read; never normalized here
    bbox: BBox
    polygon: list[tuple[float, float]] | None   # 4 points when deskew makes the box non-axis-aligned
    source: Literal["text_layer", "ocr"]
    engine_confidence: float | None  # engine-native score in [0, 1]; NOT calibrated; None for text layer
    line_id: str | None

class Page(BaseModel):
    number: int                   # 1-based, as humans count pages
    width: float; height: float; unit: Literal["pt", "px"]
    upright_rotation: Literal[0, 90, 180, 270]   # rotation applied to make the page upright
    text_source: Literal["text_layer", "ocr", "none"]
    quality: PageQuality          # estimated DPI, skew angle, blank flag, mean engine confidence
    tokens: list[Token]; lines: list[Line]; blocks: list[Block]; tables: list[Table]

class DocumentContent(BaseModel):
    document_id: UUID
    pages: list[Page]
    producers: dict[str, ComponentInfo]   # which engine and model version produced what
```

**Coordinate frame [R]
([ADR-0003](adr/0003-canonical-ir-and-coordinates.md)).** All boxes are stored normalized to
[0, 1] in the *upright page frame*: after EXIF orientation and any 90° rotation, but *before*
deskew. That is the frame a reviewer sees. OCR runs on the deskewed image, and its boxes are
mapped back through the inverse of the recorded deskew transform. A slightly rotated rectangle
becomes a 4-point polygon, and `bbox` is that polygon's bounding box. Normalized coordinates mean
the same evidence can be drawn over a render at any DPI.

### E.2 The field envelope: one structure for every extracted value

```python
class ValueStatus(StrEnum):
    EXTRACTED = "extracted"   # read from the document; has evidence (or is flagged unlocated)
    INFERRED  = "inferred"    # computed by a named deterministic rule from other fields
    MISSING   = "missing"     # searched for, not found; value is None
    CONFLICT  = "conflict"    # incompatible candidates, none chosen; value is None

class ReviewState(StrEnum):
    NOT_REQUIRED = "not_required"; REQUIRED = "required"
    CONFIRMED = "confirmed"; CORRECTED = "corrected"

class Evidence(BaseModel):
    role: Literal["value", "label", "context"]   # the value itself, its label ("Total:"), or nearby support
    page: int
    bbox: BBox
    polygon: list[tuple[float, float]] | None
    text: str                     # supporting text exactly as read
    token_ids: list[str]
    source: Literal["text_layer", "ocr"]
    granularity: Literal["char", "word", "line", "estimated"]  # see note below
    ocr_engine: str | None        # "tesseract 5.x / eng"; None for the text layer
    engine_confidence: float | None   # min over the value's tokens; mean is in the confidence block

class Candidate(BaseModel):
    value: Any | None             # typed value after normalization; None if it failed to parse
    raw_text: str
    evidence: list[Evidence]
    method: MethodInfo            # extractor, its version, rule or model ID, prompt hash if any
    extractor_score: float | None # the extractor's own score; not a probability of correctness
    rejected_reason: str | None   # e.g. "unparseable_date"

class Field(BaseModel, Generic[T]):
    value: T | None               # effective value (after any human correction)
    status: ValueStatus
    raw_text: str | None
    normalization: list[NormalizationStep]   # every change from raw_text to value, with its rule ID
    localization: Literal["located", "partial", "unlocated", "not_applicable"]
    evidence: list[Evidence]
    derived_from: list[str]       # for INFERRED: JSON paths of input fields
    inference_rule: str | None    # for INFERRED: e.g. "I-DUE-001 due_date = invoice_date + net_days"
    candidates: list[Candidate]   # every candidate considered, including losers and rejected ones
    confidence: FieldConfidence   # see E.3
    validation: list[str]         # IDs of rules that involve this field, e.g. "R-ARITH-002:pass"
    review: FieldReview           # state, reason codes, and correction metadata if corrected
```

How the three hard cases are represented:

| Case | Representation |
|---|---|
| **One field supported by several regions** (an address over three lines; a label "Invoice No." and a value to its right; a total on page 2 repeating page 1) | `evidence` is a list. Each entry has its own page and box, and a `role` (`value`, `label`, `context`). A multi-line value has several `value` entries in reading order. Repeated values on several pages each get an entry, and their agreement is a confidence feature. |
| **A region that cannot be located** (an LLM returns a value, but no tokens match it) | `localization = "unlocated"`, `evidence = []`, and the review reason `value_not_grounded` is recorded. **An unlocated value is never auto-accepted.** That is the main defense against a generative model inventing a value. `partial` means only some characters or tokens were found (for example, a value repaired from `2O26` to `2026`). |
| **Two candidate values conflict** (two different totals) | First, the resolver tries recorded deterministic tie-breakers, in order: an arithmetic rule that only one candidate satisfies (for example, R-ARITH-002, subtotal plus tax equals total); then a label match ("Amount due" beats "Balance"). If one applies, the chosen value is `extracted`, `resolution` names the rule, and the losing candidates stay in `candidates`. If none applies, `status = "conflict"`, `value = null`, every candidate is listed with its evidence, and review is required. |

**Evidence granularity.** Engines report boxes at different levels. A digital text layer gives
character boxes. Tesseract's TSV output gives word boxes with confidences [V: OCR-6]. PaddleOCR
returns boxes and scores per text *line* [V: OCR-1], as does RapidOCR, which uses converted
PaddleOCR models (its word-level option is unverified). If the OCR returns the whole line
`Total EUR 1,476.00` as one unit, the value's box can be: the whole line (`granularity="line"`), or
a sub-box estimated from character positions (`granularity="estimated"`). The evidence records
which one it is, so the evaluation can measure localization fairly and a reviewer knows how far to
trust the box.

### E.3 OCR confidence is not field confidence

These are different quantities and are stored separately:

| | OCR (engine) confidence | Field confidence |
|---|---|---|
| **Question it answers** | "How sure is the recognizer that these pixels show this string?" | "What is the probability that this field's final value equals the true value?" |
| **Produced by** | The OCR engine, per word or line. Its meaning differs by engine, and it is usually not calibrated. | DocuMind's calibrator, from many features, fitted on labeled dev data |
| **Where stored** | `Evidence.engine_confidence`, `Token.engine_confidence` | `Field.confidence.p_correct` |

Why they diverge, with two examples:

- **High OCR confidence, wrong field.** The OCR reads `PO-88812` perfectly, with high confidence,
  but the extractor assigned it to `invoice_number`. The text is right; the field is wrong.
- **Low OCR confidence, right field.** The OCR is unsure about one digit of `1,476.00`, but
  subtotal plus tax equals exactly 1,476.00 and the same total is printed again on page 2. The field
  is almost certainly right.

Field confidence is therefore a **calibrated model over features** [R]
([ADR-0008](adr/0008-confidence-and-review-policy.md)):

```python
class FieldConfidence(BaseModel):
    p_correct: float | None       # calibrated probability; None until a calibrator is fitted
    calibrator: str | None        # e.g. "isotonic-v3 fitted on bench-v0-dev, 2027-01-10"
    ocr_min: float | None         # min engine confidence over value tokens (a feature, not the answer)
    ocr_mean: float | None
    features: dict[str, float]    # extractor score, candidate margin, agreeing extractors,
                                  # label distance, repairs applied, validation outcomes, page quality
```

Until enough labeled data exists to fit a calibrator (Phase 4), `p_correct` is `None` and the
review policy uses only explicit, conservative rules (section E.5). The output never shows an
uncalibrated number labeled as a probability.

### E.4 Invoice schema v1 (abridged)

Money is a decimal **string** with an ISO 4217 currency code, never a float, because binary floats
cannot represent most decimal amounts exactly (`0.1 + 0.2 != 0.3`). Dates are ISO 8601
(`YYYY-MM-DD`). The schema identifier is `invoice/1.0.0` and follows semantic versioning:
adding an optional field is a minor version; renaming or retyping a field is a major version
([ADR-0013](adr/0013-schema-versioning-and-value-types.md)).

```python
class InvoiceV1(BaseModel):
    schema_id: Literal["invoice/1.0.0"]
    document: DocumentRef                 # id, sha256, page count, original filename (sanitized)
    processing: ProcessingInfo            # run id, status, started/finished, pipeline + component versions
    review: DocumentReview                # status, reason codes, reviewer, timestamps

    supplier: Party                       # name, address, tax_id, email, phone, iban: each a Field
    customer: Party
    invoice_number: Field[str]
    purchase_order_ref: Field[str]
    invoice_date: Field[date]
    due_date: Field[date]
    payment_terms: Field[PaymentTerms]    # raw text + parsed net days, if parseable
    currency: Field[CurrencyCode]

    subtotal: Field[Money]
    tax_total: Field[Money]
    tax_breakdown: list[TaxLine]          # rate, taxable base, amount: each a Field
    total: Field[Money]
    amount_paid: Field[Money]
    amount_due: Field[Money]

    line_items: list[LineItem]            # description, quantity, unit, unit_price, tax_rate, amount
    line_items_table: TableRef | None     # evidence for the table as a whole

    validation: list[ValidationResult]    # every rule evaluated, with outcome
    issues: list[Issue]                   # flat list of missing, conflict, unlocated, failed rules
```

`receipt/1.0.0` and `purchase_order/1.0.0` share `Party`, `Money`, `LineItem` and the field
envelope. They differ in which fields are required (a receipt has no due date; a PO has a delivery
date and no tax breakdown). The required-field sets are part of each schema version.

### E.5 Review reason codes and the initial policy

The review policy is deterministic code. A document goes to review if **any** of these hold:

| Code | Trigger |
|---|---|
| `required_field_missing` | A field required by the schema is `missing` |
| `field_conflict` | Any field is `conflict` |
| `value_not_grounded` | Any `extracted` value is `unlocated` or `partial` |
| `validation_error` | Any rule with severity `error` failed (e.g. R-ARITH-002) |
| `ocr_confusion_repaired` | A character was repaired (e.g. O→0) and no checksum confirmed it |
| `inferred_value_unapproved` | An `inferred` value whose rule is not on the auto-accept allowlist (decision M-7) |
| `low_page_quality` | Estimated DPI below the threshold, or mean engine confidence below the threshold |
| `page_failed` | A page failed to process (`partially_completed`) |
| `unknown_document_type` | Document-type routing returned `unknown` or a score below the threshold |
| `low_field_confidence` | Phase 4+: calibrated `p_correct` below the per-field threshold |

### E.6 Persistence model (PostgreSQL)

| Table | Purpose | Notes |
|---|---|---|
| `documents` | One row per distinct uploaded file | `sha256` unique; `status`; `retention_until`; `deleted_at` (tombstone) |
| `pages` | Per-page facts | Size, rotation, route, quality, render blob key |
| `pipeline_runs` | One row per processing attempt | `pipeline_version`, `config_hash`, `components` (JSONB: engine, model ID, weights sha256), status, timing |
| `stage_results` | One row per stage per run | Status, duration, artifact blob key, input hash: the basis for resuming |
| `extractions` | The machine output of a run | `schema_id`, payload (JSONB), document review status. **Never updated after it is written.** |
| `corrections` | Append-only human changes | `field_path`, old value, new value, reason, reviewer, `base_revision` |
| `review_tasks` | The queue of documents needing review | Reasons, priority, state, assignee |
| `audit_events` | Who did what, and when | Entity, action, actor, request ID, details. Contains no document content. |
| `jobs` | Managed by the queue library | See [ADR-0010](adr/0010-job-queue.md) |

**Keeping source files and extracted data consistent [R].**

1. **Content-addressed blobs.** An original is stored at `originals/<sha256[0:2]>/<sha256>`. It
   is written to a temporary file and renamed into place, so a crash never leaves a half-written
   blob under a real key. Writing the same file twice is a no-op.
2. **Blob first, then database.** The database row that references a blob is committed only after
   the blob exists. A crash between the two leaves an orphan blob (harmless, and found by the
   consistency checker), never a row pointing at nothing.
3. **Immutable runs.** Reprocessing creates a new `pipeline_run` and a new `extraction`; it never
   edits an old one. The *effective* result is the latest accepted run with its corrections
   replayed on top. Corrections record which run they apply to, and a reprocess flags corrections
   whose field changed as `needs_reapply`.
4. **Consistency checker.** `documind admin fsck` lists orphan blobs, rows whose blob is missing,
   and runs without an extraction. It deletes orphan blobs older than one hour only with `--fix`.
5. **Deletion.** `DELETE /v1/documents/{id}` marks the document, then a job deletes every blob
   (the original, renders and intermediate JSON) and every content-bearing row. A tombstone keeps
   only the ID, sha256, and deletion time, so the audit trail stays intact without the content.
   Database backups still contain deleted data until they expire; the deletion runbook says so.

### E.7 HTTP API (v1)

Errors use RFC 9457 `application/problem+json`. Every response carries an `X-Request-ID` header,
and every log line written while handling the request carries the same ID.

| Method and path | Purpose |
|---|---|
| `POST /v1/documents` | Upload (multipart). Returns 202 with document and job IDs. |
| `GET /v1/documents/{id}` | Document metadata, pages, processing and review status |
| `GET /v1/jobs/{id}` | Job status, current stage, attempts, error |
| `GET /v1/documents/{id}/extraction` | Effective result: latest accepted run with corrections applied |
| `GET /v1/documents/{id}/runs/{run_id}/extraction` | The raw machine output of one run |
| `GET /v1/documents/{id}/pages/{n}/image?overlay=evidence` | Page render, optionally with evidence boxes drawn |
| `GET /v1/review-tasks?state=pending&reason=…` | The review queue |
| `POST /v1/documents/{id}/corrections` | Correct or confirm a field (optimistic locking) |
| `POST /v1/documents/{id}/review-decision` | Approve or reject the document |
| `POST /v1/documents/{id}/reprocess` | New run, optionally with a different pipeline profile |
| `DELETE /v1/documents/{id}` | Request deletion (202; a job does the work) |
| `GET /v1/exports?format=jsonl&since=…` | Export effective values |
| `GET /healthz`, `GET /readyz`, `GET /metrics` | Liveness, readiness (database reachable, models loaded), Prometheus metrics |

**Upload**

```http
POST /v1/documents HTTP/1.1
Content-Type: multipart/form-data; boundary=----b
Idempotency-Key: 8d3f5c2e-6a51-4f0e-9b7d-2f1e0c9a7b11

------b
Content-Disposition: form-data; name="file"; filename="acme_invoice_scan.pdf"
Content-Type: application/pdf

<bytes>
------b
Content-Disposition: form-data; name="document_type_hint"

invoice
------b--
```

```json
{
  "document_id": "0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10",
  "job_id": "5a1c9e77-0d2b-4c3f-8e6a-9b4f1d2c7e08",
  "sha256": "3b1f9c0e…",
  "status": "queued",
  "deduplicated": false,
  "links": {
    "document": "/v1/documents/0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10",
    "job": "/v1/jobs/5a1c9e77-0d2b-4c3f-8e6a-9b4f1d2c7e08",
    "extraction": "/v1/documents/0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10/extraction"
  }
}
```

If the same bytes were uploaded before, the response is `200` with `"deduplicated": true` and the
existing IDs. If the same `Idempotency-Key` is reused with *different* bytes, the response is
`422`, because that is a client bug.

**Rejection**

```json
{
  "type": "https://documind.local/problems/unsupported-media-type",
  "title": "Unsupported file type",
  "status": 415,
  "detail": "The file signature matches none of: PDF, JPEG, PNG. The declared Content-Type was ignored.",
  "instance": "/v1/documents",
  "request_id": "req_7c41e2b0"
}
```

**Job status**

```json
{
  "job_id": "5a1c9e77-0d2b-4c3f-8e6a-9b4f1d2c7e08",
  "document_id": "0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10",
  "status": "processing",
  "stage": "ocr",
  "pages": {"done": 1, "total": 2},
  "attempt": 1,
  "max_attempts": 3,
  "queued_at": "2026-11-02T10:14:03Z",
  "started_at": "2026-11-02T10:14:04Z"
}
```

**Correction** (optimistic locking: `base_revision` must equal the current revision, otherwise
`409 Conflict`)

```json
{
  "field_path": "line_items[1].amount",
  "action": "correct",
  "value": "180.00",
  "reason": "OCR read 8 as 3; matches quantity × unit price",
  "base_revision": 1
}
```

```json
{
  "document_id": "0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10",
  "revision": 2,
  "field_path": "line_items[1].amount",
  "field": {"value": "180.00", "status": "extracted",
            "review": {"state": "corrected", "original_value": "130.00",
                       "corrected_by": "local-reviewer", "corrected_at": "2026-11-02T10:21:40Z"}},
  "document_review": {"status": "pending", "remaining_reasons": ["ocr_confusion_repaired"]}
}
```

A full extraction response is in section F.4.

### E.8 Interfaces that make engines and models swappable

```python
class ComponentInfo(BaseModel):
    kind: str                     # "ocr", "layout", "extractor", ...
    name: str                     # "tesseract", "paddleocr", "doctr", "rules", "llm-ollama"
    version: str                  # library version
    models: dict[str, str]        # model name → pinned revision or weights sha256
    config_hash: str

class OcrEngine(Protocol):
    info: ComponentInfo
    def recognize(self, image: PageImage, options: OcrOptions) -> OcrPageResult: ...
    # OcrPageResult: tokens in IMAGE pixel coordinates; the pipeline maps them into the IR frame

class LayoutAnalyzer(Protocol):
    info: ComponentInfo
    def analyze(self, page: Page, image: PageImage | None) -> LayoutResult: ...

class TableExtractor(Protocol):
    info: ComponentInfo
    def extract(self, page: Page, image: PageImage | None) -> list[Table]: ...

class DocumentClassifier(Protocol):
    info: ComponentInfo
    def classify(self, doc: DocumentContent) -> Prediction[DocType]: ...

class FieldExtractor(Protocol):
    info: ComponentInfo
    supported_schemas: frozenset[str]
    def propose(self, doc: DocumentContent, schema_id: str) -> list[FieldCandidates]: ...

class Calibrator(Protocol):
    info: ComponentInfo
    def p_correct(self, field_path: str, features: Mapping[str, float]) -> float: ...

class BlobStore(Protocol):
    def put_file(self, path: Path) -> BlobRef: ...      # content-addressed, atomic
    def open(self, key: str) -> BinaryIO: ...
    def delete(self, key: str) -> None: ...
```

Three rules keep these interfaces honest [R]:

1. **Adapters own all engine-specific types.** No PaddleOCR, Docling or Tesseract type crosses
   the adapter boundary, so an engine upgrade cannot ripple through the codebase.
2. **One conformance suite per interface.** For example, every `OcrEngine` must: return boxes
   inside the image; return confidences in [0, 1] or `None`; return no tokens for a blank page
   without raising; and keep word order on a synthetic line. A new engine is "supported" when it
   passes the suite.
3. **Engines are chosen by configuration**, through a registry (`ocr.engine = "tesseract"`). The
   resolved config is hashed into every run, so results always name the engine that produced them.

### E.9 Production-engineering contracts

| Concern | Now (Phases 1–4) [R] | Later, and the trigger |
|---|---|---|
| File limits | 25 MiB upload; 50 pages; each image or rendered page at most 40 megapixels; render at 200 DPI by default (300 for OCR when the estimated DPI is low), capped so a page never exceeds the pixel limit. **The size limit must be enforced by our code while streaming the upload to disk:** Starlette, which FastAPI is built on, applies no request-body limit by default [V: INF-2], and FastAPI's `UploadFile` only moves a file from memory to a temporary file after 1 MB [V: INF-1]. Pillow's own decompression-bomb threshold is about 89.5 megapixels [V: IMG-2]; we set a stricter `Image.MAX_IMAGE_PIXELS`. | Raise per profile when real documents need it |
| Type validation | Allowlist of PDF, JPEG and PNG by **file signature** (`%PDF-`, `FF D8 FF`, `89 50 4E 47 0D 0A 1A 0A`), then a full open in a sandboxed subprocess. A three-entry signature table of our own is enough; `filetype` and `puremagic` (both MIT, pure Python) are alternatives, and `python-magic` is avoided because it needs libmagic DLLs on Windows [V: IMG-3]. OWASP warns that signature checks alone are bypassable [V: INF-23], hence the full open. The declared `Content-Type` and the extension are never trusted. Filenames are kept only as sanitized metadata, never used as paths. | — |
| Malformed files | Parsing and rendering run in a **separate, short-lived subprocess** with a wall-clock timeout and, on Linux, a memory limit (`RLIMIT_AS`). A crash or hang there cannot take the worker down. | — |
| Timeouts | Per stage, from config (for example: render 30 s per page, OCR 60 s per page, LLM 120 s per document) | Tune from measured p99 latency |
| Retries | Only for errors classified transient (database connection, timeout of an optional external API): 3 attempts, exponential backoff with jitter. Deterministic failures (encrypted PDF, corrupt image) are never retried. | — |
| Idempotency | Uploads: sha256 dedup plus an optional `Idempotency-Key`. Jobs: a queueing lock on `(document_id, profile)`, so two identical jobs never run at once. Stages: outputs cached by `(input hash, stage config hash)`, so a retried job skips finished stages. | — |
| Partial failure | Page-level status. A failed page does not fail the document: it becomes `partially_completed` with review reason `page_failed`. | — |
| Background work | A PostgreSQL-backed queue and one worker process ([ADR-0010](adr/0010-job-queue.md)) | More worker processes first; Redis only if the queue itself is measured to be the bottleneck |
| Migrations | Alembic; one migration per schema change; tested up and down in CI | — |
| Configuration | One `Settings` object (pydantic-settings) from env vars and `.env`; resolved config hashed into each run | — |
| Dependencies | uv with a committed lockfile; torch through `cpu`/`cuda` extras (the same pattern as MiniRewrite); heavy engines as optional extras | — |
| Logs | JSON lines with `request_id`, `job_id`, `document_id`, `run_id`, `stage`. **No field values, OCR text or filenames** at INFO level. A redaction test enforces this. | OpenTelemetry tracing when there is more than one service |
| Model and dataset versions | `models.lock.yaml`: model ID, revision (commit hash) and sha256 of the weights. Dataset manifests with archive sha256. Every run records both. | DVC if datasets outgrow manifests and scripts |
| Privacy | Local only by default. External API adapters are off by default, need an explicit per-request flag, and are logged as "data left the machine". Configurable `retention_days`. Deletion as in E.6. | — |

---

## F. Walkthrough: one scanned invoice

**This is an illustrative example.** The company names, numbers and log lines are invented to show
how the design behaves; none of it is output from real code. Durations are deliberately omitted,
because they can only come from measurement.

### F.1 The document

`acme_invoice_scan.pdf`: two pages, scanned at about 200 DPI, no text layer.

- **Page 1:** header, supplier and customer blocks, a three-row line-item table, and totals. The
  page is skewed by about 2.4°.
- **Page 2:** payment terms ("Net 30") and bank details.
- The real values are: invoice `INV-2026-0042`; invoice date 3 April 2026, printed `03/04/2026`;
  due date printed `03/05/2026`; currency EUR. Line items: 10 × 42.00 = 420.00, 2 × 90.00 = 180.00,
  3 × 200.00 = 600.00. Subtotal 1,200.00; VAT 23% 276.00; total 1,476.00.
- The OCR makes two mistakes: it reads the invoice number as `INV-2O26-0042` (letter O for zero),
  and line 2's amount as `130.00` (3 for 8).

### F.2 Upload to final JSON, step by step

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant A as API
  participant B as Blob store
  participant D as PostgreSQL
  participant W as Worker
  participant R as Reviewer
  C->>A: POST /v1/documents (file, Idempotency-Key)
  A->>A: check size, signature, sandboxed open
  A->>B: put original (sha256 key, atomic rename)
  A->>D: insert document and job (one transaction)
  A-->>C: 202 document_id, job_id
  W->>D: claim job (row lock, SKIP LOCKED)
  W->>W: inspect, route, preprocess, OCR, layout, extract, resolve, link, validate, score
  W->>B: page renders, OCR JSON (keyed by run)
  W->>D: pipeline_run, stage_results, extraction, review_task
  C->>A: GET /v1/documents/{id}/extraction
  A-->>C: extraction, review pending (3 reasons)
  R->>A: corrections and approval
  A->>D: append corrections, audit events
  C->>A: GET /v1/documents/{id}/extraction
  A-->>C: effective values, review approved
```

| # | Stage | What happens to this document | Recorded |
|---|---|---|---|
| 1 | Ingestion | 1.8 MB is under 25 MiB. The signature is `%PDF-`. A sandboxed open finds 2 pages. sha256 is new. The blob is written, then the document and job rows. | `document.status=queued`; audit `document.created` |
| 2 | Inspection | Not encrypted. Both pages have 0 text characters and one full-page image each. The embedded image resolution implies about 200 DPI. | `pages[*].text_chars=0`, `est_dpi≈200` |
| 3a | Page routing | Both pages → OCR (no text layer). Neither is blank (ink ratio above threshold). | `route=ocr`, reason `no_text_layer` |
| 2 | Rendering | Since the estimated DPI is below 300, pages are rendered at 300 DPI. A4 at 300 DPI is 2480 × 3508 px ≈ 8.7 MP, under the 40 MP cap. | render blob keys |
| 4 | Preprocessing | EXIF: not applicable. Orientation: 0°. Deskew: −2.4° estimated, so the page is rotated by +2.4° and the affine matrix stored. Denoise: noise estimate below threshold, skipped. CLAHE contrast: applied. | `ops=[orient(0), deskew(-2.4°, M), clahe(clip=2.0)]` |
| 5 | OCR | Tokens with boxes and engine confidences. `INV-2O26-0042` has a low confidence on the `O`. `130.00` has a fairly high confidence. Boxes are mapped back through M⁻¹ into the upright frame. | OCR JSON blob; `producers.ocr={name, version, models}` |
| 6 | Layout | Lines grouped; the header row (Description, Qty, Unit price, Amount) is found by keyword match; three body rows are assigned to four columns by x-overlap. | `tables[0]`: 4 rows × 4 columns, cells with token IDs |
| 3b | Document type | "INVOICE" in the largest font near the top, "VAT", "Due date" → `invoice`. | `doc_type=invoice` (rule-based score) |
| 7a | Extraction | Rule extractors propose candidates: `invoice_number` from the token right of "Invoice No:"; two date candidates (`03/04/2026` next to "Date", `03/05/2026` next to "Due date"); totals by label; line items from the table; "Net 30" from page 2. | candidates with token IDs |
| 7b | Normalization | `INV-2O26-0042`: the invoice-number pattern expects digits in that position, so `O→0` is repaired and logged. `03/04/2026` could be 3 April (day first) or 4 March (month first), so both readings are kept for now. | `normalization=[confusable O→0 @5 (N-ID-002)]` |
| 7b | Resolution | Date order: day-first gives invoice 3 April and due 3 May, which is 30 days and matches "Net 30". Month-first gives 4 March and 5 March: 1 day, inconsistent. Rule R-DATE-003 picks day-first, and the resolution names the rule. | `invoice_date=2026-04-03`, `resolution="R-DATE-003"` |
| 8 | Evidence | Each value has its token boxes. `invoice_number` is `partial` because one character was repaired. `payment_terms` points to page 2. | evidence lists |
| 10 | Validation | R-ARITH-003 (quantity × unit price = amount) fails on line 2: 2 × 90.00 = 180.00 ≠ 130.00. R-ARITH-001 (sum of lines = subtotal) fails: 420 + 130 + 600 = 1,150.00 ≠ 1,200.00. R-ARITH-002 (subtotal + tax = total) passes: 1,200.00 + 276.00 = 1,476.00. | 9 rules: 7 pass, 2 fail |
| 7b | Inference | Rule I-LINE-001 proposes 180.00 for line 2 (quantity × unit price). With it, the lines sum to 420 + 180 + 600 = 1,200.00, which equals the subtotal. **The proposal is stored as an `inferred` candidate; it does not replace the extracted value.** | candidate `{value: 180.00, status: inferred, rule: I-LINE-001}` |
| 9 | Review policy | Reasons: `validation_error` (R-ARITH-001, R-ARITH-003), `ocr_confusion_repaired` (invoice number), `value_not_grounded` (partial localization of the invoice number). | `review.status=pending` |
| 11 | Human review | The reviewer sees page 1 with the line-2 box highlighted, sees the suggestion 180.00, and accepts it as a correction. They confirm the invoice number by looking at the image. They approve. | 2 correction events; `review.status=approved` |

### F.3 Logs for one stage (illustrative)

```json
{"ts":"2026-11-02T10:14:05.412Z","level":"info","event":"stage.finished","stage":"validation","job_id":"5a1c9e77-…","document_id":"0f8e2a4c-…","run_id":"c2d1…","rules_evaluated":9,"rules_failed":2,"failed":["R-ARITH-001","R-ARITH-003"],"duration_ms":"<measured>"}
```

The log line names the rules but not the amounts, because amounts are document content.

### F.4 The final JSON (effective values after review, abridged)

```json
{
  "schema_id": "invoice/1.0.0",
  "document": {"id": "0f8e2a4c-3b7d-4e19-9a61-5c2d8b7e4f10", "sha256": "3b1f9c0e…", "pages": 2},
  "processing": {
    "run_id": "c2d1a7f4-9e0b-4d8c-a6f3-1b2e5d4c7a90",
    "status": "completed",
    "pipeline_version": "0.4.0+g1a2b3c4",
    "config_hash": "sha256:9f2e…",
    "components": {
      "render": {"name": "pypdfium2", "version": "<pinned>"},
      "ocr": {"name": "tesseract", "version": "<pinned>", "models": {"eng": "<traineddata sha256>"}},
      "extractor": {"name": "rules", "version": "0.4.0"},
      "calibrator": null
    }
  },
  "review": {"status": "approved", "revision": 3, "reviewed_by": "local-reviewer",
             "reasons_at_submission": ["validation_error", "ocr_confusion_repaired", "value_not_grounded"]},

  "invoice_number": {
    "value": "INV-2026-0042", "status": "extracted", "raw_text": "INV-2O26-0042",
    "normalization": [{"rule": "N-ID-002", "op": "confusable_repair", "detail": "O→0 at index 5"}],
    "localization": "partial",
    "evidence": [
      {"role": "label", "page": 1, "bbox": {"x0": 0.553, "y0": 0.082, "x1": 0.640, "y1": 0.096},
       "text": "Invoice No:", "token_ids": ["p1-t41", "p1-t42"], "source": "ocr",
       "ocr_engine": "tesseract", "engine_confidence": 0.93},
      {"role": "value", "page": 1, "bbox": {"x0": 0.648, "y0": 0.081, "x1": 0.781, "y1": 0.097},
       "text": "INV-2O26-0042", "token_ids": ["p1-t43"], "source": "ocr",
       "ocr_engine": "tesseract", "engine_confidence": 0.61}
    ],
    "method": {"extractor": "rules", "rule": "X-INVNO-001 label-right-of", "version": "0.4.0"},
    "confidence": {"p_correct": null, "ocr_min": 0.61, "ocr_mean": 0.61},
    "validation": ["R-ID-001:pass"],
    "review": {"state": "confirmed", "by": "local-reviewer", "at": "2026-11-02T10:22:03Z"}
  },

  "invoice_date": {
    "value": "2026-04-03", "status": "extracted", "raw_text": "03/04/2026",
    "normalization": [{"rule": "N-DATE-001", "op": "parse", "detail": "ambiguous DMY/MDY"},
                      {"rule": "R-DATE-003", "op": "disambiguate", "detail": "DMY: due − invoice = 30 days = Net 30"}],
    "localization": "located",
    "evidence": [{"role": "value", "page": 1, "bbox": {"x0": 0.648, "y0": 0.101, "x1": 0.742, "y1": 0.116},
                  "text": "03/04/2026", "token_ids": ["p1-t47"], "source": "ocr", "engine_confidence": 0.95}],
    "review": {"state": "not_required"}
  },

  "currency": {"value": "EUR", "status": "extracted", "raw_text": "EUR", "localization": "located",
               "evidence": [{"role": "value", "page": 1, "text": "EUR", "bbox": {"x0": 0.801, "y0": 0.702, "x1": 0.836, "y1": 0.716}}],
               "review": {"state": "not_required"}},

  "subtotal":  {"value": "1200.00", "status": "extracted", "raw_text": "1,200.00", "review": {"state": "not_required"}},
  "tax_total": {"value": "276.00",  "status": "extracted", "raw_text": "276.00",   "review": {"state": "not_required"}},
  "total":     {"value": "1476.00", "status": "extracted", "raw_text": "1,476.00", "review": {"state": "not_required"}},
  "amount_due": {"value": null, "status": "missing", "localization": "not_applicable",
                 "candidates": [], "review": {"state": "not_required"},
                 "note": "Not printed. Not inferred from total: amount_paid is unknown (rule I-DUE-002 needs both)."},

  "line_items": [
    {"index": 0, "description": {"value": "A4 copy paper, box of 5 reams", "status": "extracted"},
     "quantity": {"value": "10", "status": "extracted"}, "unit_price": {"value": "42.00", "status": "extracted"},
     "amount": {"value": "420.00", "status": "extracted"}},
    {"index": 1, "description": {"value": "Toner cartridge TN-2420", "status": "extracted"},
     "quantity": {"value": "2", "status": "extracted"}, "unit_price": {"value": "90.00", "status": "extracted"},
     "amount": {
       "value": "180.00", "status": "extracted", "raw_text": "130.00",
       "candidates": [
         {"value": "130.00", "raw_text": "130.00", "method": {"extractor": "rules", "rule": "X-LINE-table-cell"}},
         {"value": "180.00", "status": "inferred", "method": {"rule": "I-LINE-001 quantity × unit_price"},
          "derived_from": ["line_items[1].quantity", "line_items[1].unit_price"]}
       ],
       "review": {"state": "corrected", "original_value": "130.00", "by": "local-reviewer",
                  "reason": "OCR read 8 as 3; matches quantity × unit price"}
     }},
    {"index": 2, "description": {"value": "Ergonomic mesh office chair", "status": "extracted"},
     "quantity": {"value": "3", "status": "extracted"}, "unit_price": {"value": "200.00", "status": "extracted"},
     "amount": {"value": "600.00", "status": "extracted"}}
  ],

  "validation": [
    {"rule": "R-ARITH-001", "version": 1, "severity": "error", "outcome": "pass",
     "fields": ["line_items[*].amount", "subtotal"], "observed": "1200.00", "expected": "1200.00",
     "note": "Re-evaluated after correction; failed at submission (1150.00 ≠ 1200.00)"},
    {"rule": "R-ARITH-002", "version": 1, "severity": "error", "outcome": "pass",
     "fields": ["subtotal", "tax_total", "total"], "observed": "1476.00", "expected": "1476.00"},
    {"rule": "R-ARITH-003", "version": 1, "severity": "error", "outcome": "pass", "fields": ["line_items[1]"]},
    {"rule": "R-DATE-001", "version": 1, "severity": "error", "outcome": "pass", "fields": ["invoice_date", "due_date"]},
    {"rule": "R-DATE-003", "version": 1, "severity": "warning", "outcome": "pass", "fields": ["invoice_date", "due_date", "payment_terms"]}
  ],
  "issues": [
    {"code": "field_missing_optional", "field": "amount_due"}
  ]
}
```

Things to notice:

- `amount_due` stays `missing`. It is tempting to copy the total, but nothing on the page says
  nothing has been paid, so the value would be invented.
- The corrected line amount keeps the original OCR text (`raw_text: "130.00"`), the inferred
  suggestion, and who changed it. The correction is an event in the `corrections` table; this JSON
  is a *view* computed from the run plus the events.
- `p_correct` is `null`, because no calibrator exists yet. The JSON does not invent a probability.

---

## G. Pipeline alternatives and the recommended baseline

Five ways to get from a page to fields. Every one of them would plug into the same resolver,
evidence linker, validator and review policy (section B.1). They differ only in how candidates
are produced.

### G.1 The alternatives

**G1. Classic modular, rules first.** Text layer or OCR → geometric lines and tables → rule
extractors (a label such as "Invoice No." plus a position relation plus a value pattern) → typed
parsers.
- *Strengths:* every step can be inspected; runs on CPU; deterministic; evidence comes for free,
  because every candidate *is* a set of tokens; nothing to train.
- *Weaknesses:* recall drops on layouts the rules never saw; line items are hard; rules accumulate.

**G2. Docling-centric.** Docling converts the document to a `DoclingDocument`, then extractors
work on that structure.
- *What is verified:* Docling's code is MIT. Its layout model, `docling-layout-heron`, is a 42.9M-parameter
  RT-DETR model under Apache-2.0. TableFormer recovers table structure and cell boxes. Every text
  item and table cell carries page and box provenance. Docling uses pypdfium2 and its own
  docling-parse, not PyMuPDF, and supports RapidOCR, EasyOCR, Tesseract and other OCR engines
  [V: LAY-1, LAY-2, LAY-3, LAY-4, LAY-7].
- *Strengths:* strong layout and table structure without our own model work.
- *Weaknesses:* a large dependency (torch, several models). Its document model becomes ours unless
  an adapter isolates it. It releases very often (2.141.0 on 2026-10-20 [V: LAY-1]). We would learn
  less about how the internals work.

**G3. OCR plus a small local LLM with schema-constrained decoding.** Serialize the IR as lines with
coordinates → a text LLM through a runtime that forces output to match our JSON Schema → candidates
→ ground every value back to tokens.
- *What is verified:* Ollama accepts a JSON Schema in `format` [V: RUN-1]. llama.cpp supports GBNF
  grammars and JSON-schema constraints, with documented gaps such as broken nested `$ref`
  [V: RUN-2]. Qwen3-4B-Instruct-2507 (4.02B parameters) and Qwen3-1.7B are Apache-2.0
  [V: MOD-12]. Phi-4-mini-instruct (3.84B) is MIT [V: MOD-15].
- *Strengths:* tolerant of layout variation; far less rule writing.
- *Weaknesses:* can invent values (grounding catches unlocated ones); slow on CPU (to be measured);
  not bit-for-bit reproducible across runtime versions; prompts and quantizations must be
  versioned like models.

**G4. OCR-free vision-language model (VLM).** Page image → small VLM → JSON.
- *What is verified:* Qwen3-VL-2B/4B, Qwen3.5-2B/4B and granite-vision-4.1-4b are Apache-2.0.
  Granite Vision 4.1's card says it was trained for key-value extraction and tables. Florence-2
  (0.23B/0.77B, MIT) has an `<OCR_WITH_REGION>` task. Donut-base is MIT, and a CORD fine-tune
  exists [V: MOD-6, MOD-7, MOD-10, MOD-11, MOD-14].
- *Excluded by license:* Qwen2.5-VL-**3B** uses the *Qwen Research License* (non-commercial), unlike
  the 7B (Apache-2.0) [V: MOD-9].
- *Excluded by memory:* olmOCR-2 states "at least 12 GB of GPU RAM" [V: LAY-12].
- *Considered, not planned:*
  - PaddleOCR-VL (0.9B, Apache-2.0) parses whole pages but runs on the Paddle stack and states no
    VRAM figure [V: OCR-5].
  - granite-docling-258M (Apache-2.0) converts pages to DocTags, which is conversion rather than
    field extraction [V: LAY-6].
- *4-bit loading:* in-process 4-bit loading with bitsandbytes NF4 has PyPI wheels for both Linux
  and Windows [V: RUN-6].
- *Strengths:* uses visual cues (bold, position, logos); no OCR errors to compound.
- *Weaknesses:* tight on 8 GiB (see G.3); impractical on the CPU-only laptop; no reliable evidence
  boxes unless the model emits grounded coordinates, and those must be verified; the hardest to
  debug.

**G5. OCR plus a layout-aware token classifier.** OCR tokens with boxes → a fine-tuned encoder
labels each token (BIO tags such as `B-TOTAL`) → spans become candidates.
- *What is verified:* LiLT-RoBERTa-base has 130.8M parameters, reads text plus 2-D boxes only, and
  is MIT [V: MOD-4]. LayoutLM v1 is MIT. **LayoutLMv2, LayoutXLM and LayoutLMv3 are CC BY-NC-SA 4.0
  (non-commercial, share-alike)** [V: MOD-1, MOD-2, MOD-3].
- *Strengths:* evidence comes by construction (every predicted token has a box); small enough to
  fine-tune on 8 GiB (see G.3); confidence per token comes from a softmax that we can calibrate.
- *Weaknesses:* needs token-level labels; line items need an extra grouping step (relation
  extraction); a new document type means new labels and retraining.

### G.2 Comparison

| Criterion | G1 Rules | G2 Docling | G3 OCR + text LLM | G4 VLM | G5 Token classifier |
|---|---|---|---|---|---|
| Runs on the CPU-only laptop | Yes | Yes. Docling's docs report CPU throughput, measured on other hardware [V: LAY-5]. | Yes, slowly (to measure) | Barely; not as a default | Inference yes; training needs the GPU laptop |
| GPU needed | No | No | Optional | In practice yes | For training |
| Evidence | By construction | From Docling provenance | Must be grounded after the fact | Must be grounded after the fact | By construction |
| Can it invent values? | No | No (it is not generative) | Yes | Yes | No (it only labels tokens that exist) |
| Unseen layouts | Weak | Helps tables, not field semantics | Strong (to measure) | Strong (to measure) | Medium; depends on training data |
| Labeled data needed | Dev set only | Dev set only | Dev set only | Dev set only | Hundreds of labeled documents |
| Determinism | Full | Model-deterministic | Partial | Partial | Model-deterministic |
| License risk | None | Low (code MIT; per-model licenses vary; mixed tags on `docling-models`) [V: LAY-1] | Low with Qwen3 or Phi | Model-specific (see G.1) | Low with LiLT; high with LayoutLMv3 |
| What you learn | Geometry, parsing, rules | Using a framework | Prompting, constrained decoding, grounding | Multimodal models | Fine-tuning, labels, calibration |

### G.3 Memory estimates for the model-based options [E]

How to read this table:

- **Weights:** parameters × bytes per parameter. bf16 is 2 bytes. "4-bit" formats store 4-bit
  values plus per-group scales, so I assume 4.5–5.0 effective bits per weight (0.5625–0.625 bytes).
  That is an assumption; the real number is the size of the downloaded file, so measure it.
- **KV cache:** the attention keys and values kept for every token in the context:
  `2 (K and V) × layers × KV heads × head dim × 2 bytes (fp16)` per token. The layer and head counts
  come from each model's `config.json` [V: MOD-12, MOD-10].
- **1 GiB** = 1,073,741,824 bytes. An "8 GB" RTX 4060 has about 8 GiB.
- **Not included:** the CUDA context, the runtime's own buffers, and activations. As a planning
  margin I reserve about 1 GiB for those. That margin is an assumption; measure it with
  `torch.cuda.mem_get_info()` or `nvidia-smi`.

| Model (license) | Params [V] | bf16 weights | 4-bit weights | KV cache per token | KV for 4,096 tokens | Fits in 8 GiB? |
|---|---|---|---|---|---|---|
| Qwen3-1.7B (Apache-2.0) | 2,031,739,904 | 2.03e9 × 2 B = **3.78 GiB** | × 0.5625–0.625 B = **1.06–1.18 GiB** | 2×28×8×128×2 B = **112 KiB** | **448 MiB** | Yes, even bf16. Also the realistic CPU candidate. |
| Qwen3-4B-Instruct-2507 (Apache-2.0) | 4,022,468,096 | **7.49 GiB** | **2.11–2.34 GiB** | 2×36×8×128×2 B = **144 KiB** | **576 MiB** | bf16: no (weights alone use ~94%). 4-bit: likely, with room for an 8k context (1.13 GiB of KV). |
| Phi-4-mini-instruct (MIT) | 3,836,021,760 | **7.15 GiB** | **2.01–2.23 GiB** | config not fetched | — | 4-bit: likely |
| Qwen3-VL-4B-Instruct (Apache-2.0) | 4,437,815,808 | **8.27 GiB** | **2.32–2.58 GiB** | 144 KiB (same text-model shape) | **576 MiB** | bf16: no (weights alone exceed 8 GiB). 4-bit: plausible (see image tokens below). |
| Qwen3.5-4B (Apache-2.0) | 4,659,865,088 | **8.68 GiB** | **2.44–2.71 GiB** | config not fetched; may use a different attention design, so it is not estimated | — | bf16: no. 4-bit: plausible. |
| granite-vision-4.1-4b (Apache-2.0) | 3,997,203,904 | **7.45 GiB** | **2.09–2.33 GiB** | config not fetched | — | bf16: no. 4-bit: plausible. |
| Florence-2-large (MIT) | 776,721,497 | **1.45 GiB** | — | (encoder-decoder) | — | Yes |
| Donut-base (MIT) | ≈202M, estimated: the 809,168,699-byte fp32 file ÷ 4 bytes. No count is stated. | ≈0.38 GiB | — | — | — | Yes (inference) |
| LiLT-RoBERTa-base (MIT) | 130,755,522 | fp32: 0.49 GiB | — | — | — | Yes (see training below) |
| olmOCR-2-7B (Apache-2.0) | ≈7B | — | — | — | — | **No.** The publisher states at least 12 GB [V: LAY-12]. |

**Image tokens for VLMs [E].** A VLM turns the page image into tokens, and those tokens take KV
cache like text does.
- Qwen3-VL-4B's vision config has 16-pixel patches [V: MOD-10]. If, like Qwen2.5-VL, it merges
  2×2 patches into one token (an assumption; check the processor config), each token covers
  32×32 pixels.
- An A4 page at 150 DPI is 1240 × 1754 px, so ⌈1240/32⌉ × ⌈1754/32⌉ = 39 × 55 = **2,145 image
  tokens**.
- With ~1,000 prompt and output tokens: 3,145 × 144 KiB ≈ **442 MiB of KV cache**.
- At 300 DPI the token count roughly quadruples (78 × 110 = 8,580). This is why VLM inference
  should use a capped resolution, and why that cap is itself an accuracy trade-off to measure.

**Fine-tuning memory [E].** Full fine-tuning with AdamW and mixed precision keeps fp32 weights,
fp32 gradients and two fp32 Adam moments: 4 + 4 + 4 + 4 = **16 bytes per parameter**, before
activations.

- **LiLT-base:**
  - Model and optimizer state: 130,755,522 × 16 B = **1.95 GiB**.
  - Activations, using the per-layer estimate `s·b·h·(34 + 5·a·s/h)` bytes from Korthikanti et al.
    (2022, arXiv 2205.05198; the formula is from my knowledge and the ID was not re-checked in this
    session), with sequence s = 512, batch b = 8, hidden h = 768, heads a = 12:
    512·8·768·(34 + 40) = 232,783,872 B per layer × 12 layers = **2.60 GiB**. With b = 4 it is
    1.30 GiB.
  - Total ≈ 3.3–4.6 GiB plus LiLT's separate layout stream and allocator overhead. **Feasible on
    8 GiB on paper.** Experiment E08 measures `torch.cuda.max_memory_allocated()` before
    any claim is made.
- **A 4B VLM with QLoRA** (4-bit frozen base plus small trainable adapters [V: PAP-25, PAP-24]):
  - Weights: 2.3–2.6 GiB.
  - Adapters plus their Adam state: hundreds of MiB at most, depending on rank.
  - Activations with gradient checkpointing.
  - The logits tensor, which often surprises people: vocabulary 151,936 × 3,145 tokens × 4 B (fp32)
    = **1.78 GiB** if computed over the whole sequence, versus about 0.28 GiB if computed only for
    ~500 answer tokens.
  - **Plausible but not promised.** It would be attempted only after E10 shows the zero-shot model
    is worth adapting.

### G.4 Recommendation [R]

1. **Baseline (Phases 1–2): G1**, with Tesseract as the first OCR engine and pypdfium2 for PDFs.
   - It is the only option that runs on the CPU-only laptop with no model downloads, gives
     evidence by construction, and cannot invent values.
   - Its weaknesses are *measurable*: experiment E02 tests it on held-out templates. That makes it
     the honest baseline every later idea must beat.
2. **Docling (G2) as an optional adapter, not the backbone.** It earns a place in the
   `LayoutAnalyzer`/`TableExtractor` slots only if E04 shows it beats the heuristic line-item
   extractor on our benchmark. Isolating it behind an adapter limits the damage of its release
   pace.
3. **G3 as an optional second candidate generator (Phase 3)**, alongside rules. Start with
   Qwen3-4B-Instruct-2507 in 4-bit through Ollama on the GPU laptop, and Qwen3-1.7B for CPU.
   Adopt it only if E06 shows a recall gain on unseen templates *with no rise in the silent-error
   rate*.
4. **G5 (LiLT) and G4 (small VLMs) are Phase 5 experiments.** They are compared on the frozen test
   set against the best G1 or G1+G3 configuration. Fine-tuning is optional.

---

## H. Risk register

L is likelihood and I is impact: H (high), M (medium) or L (low). All mitigations are
recommendations [R].

| ID | Category | Risk | L | I | How we would notice | Mitigation | Phase |
|---|---|---|---|---|---|---|---|
| R01 | Resources | The development laptop has no NVIDIA GPU, so model-based stages are slow there | H | M | Stage latency in E01 and E06 | CPU-first defaults (Tesseract, rules); stage-output caching; GPU work on the training laptop | 1–5 |
| R02 | Operations | WSL2 and Docker are unverified on both machines. This laptop already blocks `.venv\Scripts\*.exe` launchers, which suggests endpoint policies that may also block Docker. | M | H | Phase 0 checks | Check first. Fallbacks: PostgreSQL installed natively on Windows, or SQLite for Phase 1 only ([ADR-0009](adr/0009-database-postgresql.md) has the trigger). | 0 |
| R03 | Operations | Blocked launchers break commands such as `uvicorn`, `alembic` and `pytest` | H (observed) | L | Already observed | Always use `python -m <tool>` in docs, scripts and Compose commands | 1 |
| R04 | Accuracy | The Tesseract baseline is weak on receipts and noisy scans | M | L | E01 | That is acceptable for a baseline. Do not tune it; run the E01 bake-off early in Phase 2. | 2 |
| R05 | Accuracy | Rules do not generalize to unseen layouts | H | M | E02 recall on held-out templates | Label-proximity features; LLM candidates (E06); LiLT (E08) | 1–5 |
| R06 | Accuracy | An LLM or VLM produces plausible values that are not on the page | M | H | Grounding (`unlocated`), validation, E05/E06 | Never auto-accept an unlocated value; measure the grounding false-match rate | 3, 5 |
| R07 | Accuracy | An OCR digit error that stays arithmetically consistent (total and subtotal misread the same way) passes every rule | L–M | H | Only labeled evaluation and audits | Numeric-token accuracy metric; the same value repeated across pages as a feature; a random audit of auto-accepted documents (Phase 4) | 2–4 |
| R08 | Accuracy | Too little labeled data to set reliable thresholds; over-confidence on new suppliers | H | H | Wide bootstrap intervals; ECE per template group | Conservative rule-based policy until enough data; report the rule-of-three bound (section I.4) | 4 |
| R09 | Data and licensing | Dataset terms unclear or non-commercial (SROIE, DocILE, FUNSD, XFUND) | H | M | `license` field in every manifest | Dataset policy ([ADR-0021](adr/0021-datasets-and-benchmark.md)); keep unclear-license data local only; never publish models trained on it | 1 |
| R10 | Data | Leakage between splits (same template or supplier; degraded copies of one document) | M | H | Split-integrity tests; perceptual-hash duplicate check | Group-aware splits (section I.3) | 1 |
| R11 | Data | The benchmark is unlike your real documents (synthetic invoices, Indonesian receipts) | H | M | Metrics reported per source | A small private set of real documents (decision M-9) | 1–3 |
| R12 | Resources | 8 GiB of VRAM: bf16 VLMs do not fit; long image-token sequences may run out of memory even at 4-bit | H | M | Arithmetic in G.3; E10 measurements | 4-bit; capped image resolution; models stay optional | 5 |
| R13 | Resources | WSL2 gives Linux 50% of Windows RAM by default [V: INF-18], about 7.8 GB, shared by PostgreSQL, the worker and models | M | M | Out-of-memory kills; peak RSS in E01 | One model-holding worker; measure; raise `memory` in `.wslconfig` only if needed (decision M-11) | 1–5 |
| R14 | Operations | Dependency conflicts: PaddlePaddle's docs advise a clean environment [V: OCR-3]; docTR needs `opencv-python` while RapidOCR needs the headless build, and both provide `cv2` [V: OCR-8, OCR-9] | M | M | Install failures; import errors | Engines as optional extras, tested separately; prefer RapidOCR (ONNX) over the Paddle framework | 2 |
| R15 | Security | Hostile PDFs or images: parser loops, memory blow-ups, decompression bombs. Real 2026 pypdf advisories include an infinite loop at EOF and high memory use [V: PDF-5]; PDF.js had arbitrary-JavaScript CVE-2024-4367 [V: INF-24]. | M | H | Subprocess timeouts and crashes | Signature allowlist, limits, sandboxed subprocess with time and memory limits, keep parsers updated, never execute PDF JavaScript | 1–2 |
| R16 | Privacy | Invoices contain personal data (names, addresses, bank details). It can leak into logs, Git, per-document evaluation reports or external APIs. | M | H | Redaction tests; pre-commit check | No content at INFO level; no real documents or their evaluation reports in Git; external adapters off by default | 1–4 |
| R17 | Privacy | Deletion misses derived files, caches, exports or backups | M | M | `fsck` after a deletion test | Blob keys prefixed by document ID; a deletion test; the runbook states the backup window | 4 |
| R18 | Operations | Too many engines and too much infrastructure for one learner | H | M | Stages that do not close | Stage gates; ADR triggers; at most one new engine per phase | All |
| R19 | Operations | Fast-moving dependencies (Docling, transformers 5.x, Ollama) break adapters | H | M | Conformance tests fail after an upgrade | Lockfile; pinned model revisions; conformance suites; heavy engines as optional extras | 2–5 |
| R20 | Licensing | AGPL, non-commercial or restricted parts enter the default install: PyMuPDF (AGPL), LayoutLMv3 (NC), Qwen2.5-VL-3B (research license), Surya and Marker weights (revenue and competition limits), MinerU (custom license) [V: PDF-1, MOD-3, MOD-9, OCR-11, LAY-8, LAY-9] | M | H | A license check in CI; `license` field in `models.lock.yaml` | Dependency and model license policy ([ADR-0019](adr/0019-project-license-and-dependency-policy.md)) | 1 |
| R21 | Maintenance | Upstream projects stop: the Table Transformer repo was archived on 2026-09-21 [V: LAY-10]; the community MinIO repo was archived in April 2026 [V: INF-25]; EasyOCR has had no release since 2024-09 [V: OCR-10] | M | M | Release activity | Do not make them defaults | — |
| R22 | Evaluation | Over-fitting to the dev set by repeated tuning; peeking at the test set | M | H | The harness logs every test-split run | Test split only at phase milestones, behind a `--final` flag | 1–5 |

---

## I. Testing and evaluation strategy

### I.1 Software tests

| Layer | What it covers | Runs |
|---|---|---|
| Unit | Pure functions: parsers, geometry transforms, every validation rule (including tolerance edges), every metric (against hand-computed examples) | Every commit; under a minute on CPU |
| Property-based | Parsers never raise on arbitrary strings; geometry round trips (transform then inverse returns the box); money arithmetic. Recommended tool: Hypothesis (its license was not checked in this session). | Every commit |
| Conformance | One shared suite per interface (`OcrEngine`, `FieldExtractor`, …), run against every adapter, including a fake engine that returns fixed tokens | Every commit (fake); per engine, marked `engine` |
| Contract | Generated JSON Schema of `invoice/1.x` and the HTTP API compared to committed snapshots; a change needs a deliberate snapshot update and a version decision | Every commit |
| Integration | Real PostgreSQL: migrations up and down; repositories; queue claim, retry and lock behavior; blob store atomicity | Every commit when Docker is available; marked |
| End-to-end | Upload → job → result through HTTP against Compose; kill-the-worker-mid-job test; deletion test | Before merging a phase |
| Regression (evaluation) | `smoke` suite of 5 synthetic documents with exact expected outputs (the pipeline is deterministic without an LLM) | Every commit |

### I.2 Metric definitions

All metrics are computed by `documind eval run`. The report records the suite, split, manifest hash,
pipeline config hash, component versions and hardware.

**OCR**

- **CER** = (S + D + I) / N:
  - S, D and I are the character substitutions, deletions and insertions in a minimum edit
    alignment. N is the number of reference characters.
  - It is computed **per line**: predicted lines are matched to gold lines by IoU ≥ 0.5. An
    unmatched gold line counts as all deletions, and an unmatched predicted line as all
    insertions. This keeps reading-order differences from looking like recognition errors.
  - It is reported **pooled** (total edits ÷ total characters), not as a mean of per-page rates.
- **WER**: the same calculation over whitespace-separated words.
- **Tool and normalization:** `jiwer` 4.0.0 (Apache-2.0) computes CER and WER, but its default CER
  transform only strips outer whitespace [V: DS-19].
  - **No standard normalization exists** [V: DS-19], so ours is defined and versioned: Unicode NFC,
    whitespace runs collapsed, case kept.
  - A second, "lenient" variant also applies NFKC and casefolding. Unicode warns that NFKC removes
    formatting distinctions, so it is not the default [V: DS-20].
- **Numeric-token accuracy**: the share of gold words containing a digit that are recognized
  exactly. CER treats every character the same, but one wrong digit in `1,476.00` costs far more
  than one wrong letter in a description.
- **Limitations:**
  - CER can exceed 1.0 when there are many insertions.
  - It depends entirely on the normalization chosen.
  - Gold transcriptions contain errors too.
  - It says nothing about which errors matter.

**Field extraction (per document and field)**

- **Outcomes:**
  - **TP**: the prediction is non-null and equals the gold value.
  - **FP**: the prediction is non-null and (the gold is null, or the values differ).
  - **FN**: the gold is non-null and (the prediction is null, or the values differ).
  - **TN**: both are null.
- A wrong value therefore counts as both an FP and an FN. This is the usual convention in
  key-information extraction, and it punishes a wrong value more than a missing one.
- **Formulas:** Precision = TP/(TP+FP), Recall = TP/(TP+FN), F1 = their harmonic mean. Reported
  per field, micro-averaged (all field instances pooled) and macro-averaged (mean over fields).
- **Equality is type-aware** and lives in a versioned comparator registry:
  - money: `Decimal` equality plus the currency;
  - dates: ISO equality;
  - identifiers: NFKC, uppercase, whitespace removed;
  - free text: exact after whitespace and case normalization, with **ANLS** reported alongside.
    ANLS is the similarity measure introduced with the Scene-Text VQA benchmark [V: PAP-33]:
    1 − normalized Levenshtein distance, set to 0 below 0.5.
- **Wrong-value rate** = (non-null and wrong) ÷ non-null predictions. It is reported separately
  because F1 hides the asymmetry: a wrong total is worse than a missing one.
- **Limitations:** the comparator choices change the numbers, which is why they are versioned. And
  F1 averages over fields whose business cost differs.

**Line items**

- Predicted rows are matched to gold rows by the **Hungarian algorithm** (Kuhn, 1955), which
  maximizes the total row similarity (the mean of per-attribute similarities). Pairs below 0.5
  similarity are left unmatched.
- Reported: P/R/F1 per attribute over matched and unmatched rows; row-count error
  |n_pred − n_gold|; and the share of documents with every line item exact.
- Where a gold table structure exists, **GriTS** [V: PAP-12] scores the cell grid. TEDS
  [V: PAP-11] is an alternative.
- **Limitations:** matching thresholds affect the score; partially correct rows still earn partial
  credit.

**Evidence localization**

- For a field with a gold box, the predicted `value` evidence regions are unioned per page and
  compared to the gold box. **Localized** means the page is the same and IoU ≥ 0.5.
- **Grounding precision**: among non-null predictions, the share whose evidence overlaps the gold
  box. This catches the right number taken from the wrong place. For example, `100.00` taken from a
  line item when the total is also 100.00 counts as correct under value equality, but it is a
  grounding error.
- **Token recall**: the share of gold value tokens whose centers fall inside predicted evidence.
  It is fairer to line-level evidence, which IoU penalizes.
- **Limitations:** annotators draw boxes with different tightness; values that span several
  regions are hard to score.

**Validation**

- **Detection rate** = documents with at least one wrong required field *and* at least one failed
  error-severity rule ÷ documents with at least one wrong required field.
- **False-alarm rate** = documents with all fields correct and at least one failed rule ÷ documents
  with all fields correct.
- **Per-rule precision** = the share of a rule's failures in which at least one of its fields was
  actually wrong.
- Measured on real errors, and through **error injection** (experiment E14): take gold
  extractions, apply digit swaps, decimal shifts (×10, ÷10), dropped line items and swapped
  day/month, then measure which rules fire.
- **Limitations:** injected errors are not distributed like real OCR errors, and consistent errors
  are invisible to arithmetic rules (R07).

**Review and selective prediction**

- **Review rate** = documents sent to review ÷ documents processed. **Coverage** = 1 − review rate.
- **Silent-error rate (risk)** = auto-accepted documents with at least one wrong required field ÷
  auto-accepted documents.
- **Risk-coverage curve** [V: PAP-22]: plot risk against coverage while sweeping the thresholds;
  summarize with the area under it (AURC).
- **Straight-through rate** = documents auto-accepted *and* with every required field correct
  (TP or TN) ÷ all documents.

**Calibration**

- **ECE** = Σ over bins of (n_b / N) · |accuracy_b − mean confidence_b|, with 10 bins. It is
  reported with both equal-width and equal-count bins, because with little data it is sensitive to
  binning [V: PAP-21].
- **Brier score** = mean of (p − y)². Also a reliability diagram.
- **Limitations:** ECE is noisy at small N, so it is always reported with a bootstrap interval.

**Performance**

- Latency p50/p95 per page and per stage, from `stage_results`.
- Throughput in pages per minute at steady state, for a stated number of workers.
- Peak RSS, and peak VRAM from `torch.cuda.max_memory_allocated()` plus sampled `nvidia-smi`.
  NVIDIA notes that some NVML queries are not supported under WSL2 [V: INF-17].
- Cost: zero for local runs. For optional external APIs, tokens and price per call are recorded.
- **Every performance number names the machine it was measured on.**

### I.3 Building the first benchmark (bench-v0) [R]

**Composition.** About 150 documents to start, chosen to cover different layouts, not to be large:

| Source | Docs | Why | License [V] |
|---|---|---|---|
| Our synthetic invoice generator (HTML templates → PDF → optional scan degradation) | ~60 from ≥ 12 templates | Exact labels including boxes; controlled degradations (skew, noise, blur, JPEG, low DPI) for ablations | Ours |
| FATURA: 10,000 synthetic invoice images from 50 templates, with region boxes in 24 classes | ~40 from 20 templates | Different layouts; known template IDs make grouped splits easy | CC BY 4.0 [V: DS-15] |
| CORD v2: Indonesian receipts, 800/100/100 split, word boxes with category labels | ~50 from its dev and test splits | Real receipt photos; thousands-separator formats; a receipt schema | CC BY 4.0 [V: DS-1] |
| Your own invoices and receipts | 20–40 | Realism. **Private: never committed, never in a published report.** | Yours (decision M-9, approved 2026-10-21) |
| Optional: SROIE (receipts; licence unclear) and DocILE (invoices; research access by request) | — | More realistic invoices | Unclear or research-only [V: DS-2, DS-5]; local use only (decision M-8, approved 2026-10-21). DocILE access must first be requested by you. |

**Labeling.**

- Gold labels are JSON in our own schema, plus a box for each value.
- Tool: **Label Studio** Community (Apache-2.0). Its OCR template draws rectangles or polygons
  with a per-region transcription, and its exports include JSON and COCO [V: INF-20].
- A separate ~30-page subset gets line-level transcriptions for the OCR metrics. It is the most
  expensive labeling, so it is kept small.
- `eval/LABELING_GUIDE.md` (created in Phase 1) records the hard cases.
  Examples: which number is "total" when a rounding line follows it; tax-inclusive receipts;
  `amount_due` after a partial payment.
- About 10% of documents are labeled twice to estimate label noise.

**Splits and leakage.**

- **Group, then split.** The group key is the template ID (synthetic data and FATURA), the
  supplier (real documents) and the source document (all degraded copies of one scan stay
  together). Without this, the test set measures memorization of layouts.
- bench-v0 has only **dev** and **test** splits, because nothing is trained in Phases 1–4. Phase 5
  training data comes only from groups that are not in test (CORD train, other FATURA templates,
  other synthetic templates).
- **Freezing.** The test manifest's sha256 is committed. The harness refuses `--split test`
  without `--final`, and logs every such run. Kapoor and Narayanan document how common leakage is
  in ML-based science [V: PAP-31].

### I.4 Comparing systems honestly

- **Baseline first.** The Phase 1 result on bench-v0 dev becomes `eval/baselines/bench-v0-dev.json`.
  Every later change is reported as a difference from a named baseline.
- **Paired comparisons.** Both systems run on the same documents. A **paired bootstrap** over
  documents (resample documents with replacement, recompute the difference, and take the
  2.5th–97.5th percentile) gives the confidence interval of the difference.
- **What 50 documents can show [E].** For a success rate of p = 0.80 on n = 50 documents, a 95%
  normal-approximation interval is
  ±1.96 × √(0.8 × 0.2 / 50) = ±1.96 × 0.0566 = **±0.111**: about ±11 percentage points. Two systems
  5 points apart on 50 documents are not distinguishable without pairing, and often not even with
  it.
- **What zero errors can show [E].** If n auto-accepted documents contain zero silent errors, the
  95% upper bound on the true rate is about 3/n (the "rule of three"). **Claiming a silent-error
  rate of 1% or less needs about 300 error-free auto-accepted documents.** Until then, the report
  states the bound, not "0% errors".

### I.5 Ablations (each changes one thing, on the same split, compared with a paired bootstrap)

| Ablation | Question it answers |
|---|---|
| Preprocessing: none, each operation alone, all (deskew, denoise, CLAHE, binarize, upscale) × OCR engine (E03) | Which steps help recognition, and which hurt? For example, denoising can erase decimal points. |
| Render DPI 150 / 200 / 300 | Accuracy versus latency |
| Text layer versus OCR on digital PDFs | How reliable are real text layers? |
| Validation rules on/off | How much of the silent-error reduction comes from rules? |
| Inference rules on/off | Do inferred candidates help reviewers or add noise? |
| Label-proximity features on/off | How much do layout cues matter to the rules? |
| LLM candidates on/off (E06) | Does a second generator improve recall without adding errors? |

### I.6 Continuous integration gates

- **Every commit:** ruff; unit, property, conformance (fake engine) and contract tests; the
  `smoke` evaluation with exact expected outputs.
- **Before merging a phase:** integration and end-to-end tests; the full dev suite, compared with
  the baseline.
- **At a phase milestone only:** the frozen test suite, with `--final`. Results are committed to
  `eval/baselines/`; private-data results are kept out of Git.

---

## J. Phased roadmap

Every stage follows the same loop you use for MiniRewrite: explain the design, implement only that
stage, run the tests, report real results, update the docs, then stop for your review. **Exit
criteria are measurements, not "it runs".**

**Experiment catalog**

| ID | Experiment | Phase |
|---|---|---|
| E00 | Geometry round trip | 1 |
| E01 | OCR engine bake-off | 2 |
| E02 | Rules on unseen templates | 1, 3 |
| E03 | Preprocessing ablation | 2 |
| E04 | Line items: heuristic vs Docling | 2 |
| E05 | Evidence-grounding oracle test | 3 |
| E06 | Rules vs rules + LLM | 3 |
| E07 | Calibration and selective prediction | 4 |
| E08 | LiLT fine-tuning | 5 |
| E09 | Donut on CORD | 5 |
| E10 | Small VLMs, zero-shot | 5 |
| E11 | OCR recognition fine-tuning (optional) | 5 |
| E12 | Job-queue spike | 1 |
| E13 | GPU environment spike | 5 (or earlier) |
| E14 | Validation error injection | 3 |

### Phase 0: Prerequisites (not code)

- **Decisions:** M-1 (where the project lives) and M-2 (license) were both approved on 2026-10-21.
- **Checks on both machines:**
  - WSL2 (`wsl --status`) and Docker.
  - Tesseract installs on Windows (UB Mannheim installer) and on Ubuntu (`apt install tesseract-ocr`)
    [V: OCR-6].
  - The training laptop's OS, driver, Python and CUDA versions.
- **Exit:** the results are recorded in `docs/ENVIRONMENT.md`.

### Phase 1: Minimal working vertical slice

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 1.1 | Repository skeleton, `Settings`, domain types (IR, geometry, field envelope); **E00** geometry round trip | E00 part (a) passes: known boxes pushed through the forward transforms and back keep IoU ≥ 0.99 |
| 1.2 | Ingestion checks; PDF inspection, text layer and rendering through pypdfium2; `python -m documind process file.pdf` writes JSON | Golden tests on generated PDFs; a malformed-file test corpus is rejected cleanly |
| 1.3 | Tesseract adapter; `OcrEngine` conformance suite | The conformance suite passes; OCR output appears in the IR |
| 1.4 | Rules for 8 header fields (supplier name, invoice number, invoice date, due date, currency, subtotal, tax, total); parsers; resolver; arithmetic and date rules; evidence | Every output field has a status and evidence, or is explicitly `missing` |
| 1.5 | Synthetic generator v0; evaluation harness v0; bench-v0 dev manifest; baseline report; **E02** first pass | `eval/baselines/bench-v0-dev.json` committed, with confidence intervals |
| 1.6 | FastAPI, PostgreSQL, Alembic, worker, Compose; **E12** queue spike (crash and resume) | Upload → job → JSON over HTTP; the kill-the-worker test passes |

### Phase 2: Robust OCR and document layout

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 2.1 | Preprocessing operations, each recorded with its transform; **E03** ablation | An ablation table with confidence intervals; default operations chosen from the data |
| 2.2 | RapidOCR and docTR adapters (optional extras); **E01** bake-off; PaddleOCR natively only if E01 shows a need for its orientation or unwarping modules | Default OCR engine chosen by numeric-token accuracy and CER on dev, within a CPU latency budget; ADR-0005 updated |
| 2.3 | Line grouping, XY-cut reading order, detection of garbage text layers | Unit tests; page-routing confusion table |
| 2.4 | Heuristic line-item extractor; Docling adapter; **E04** | Line-item F1 reported for both; the winner becomes the default |
| 2.5 | Sandboxed parsing subprocess with time and memory limits; hostile-file corpus | Hostile files fail fast, with the right error codes |

### Phase 3: Structured extraction and evidence

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 3.1 | Full `invoice/1.0.0`, `receipt/1.0.0` and `purchase_order/1.0.0` schemas; JSON Schema snapshots | Contract tests |
| 3.2 | Complete validation rules; **E14** error injection | Detection and false-alarm rates per rule |
| 3.3 | General evidence linker; **E05** oracle grounding | Grounding precision and recall on gold values |
| 3.4 | Optional LLM candidate generator (Ollama, JSON Schema); **E06** | Adopted only if recall on unseen templates rises *and* the silent-error rate does not |
| 3.5 | Rule-based document-type routing | Confusion matrix on dev |

### Phase 4: Human review and production hardening

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 4.1 | Review UI; corrections API with optimistic locking; audit events | A full review session works through the UI; the concurrency test returns 409 |
| 4.2 | Calibrator; **E07**; thresholds chosen on dev | Risk-coverage curve and ECE on test (`--final`), with the rule-of-three statement |
| 4.3 | Idempotency, retries, resuming from a stage, retention, deletion, `fsck` | Deletion test passes; `fsck` is clean after chaos tests |
| 4.4 | Metrics endpoint, log-redaction tests, runbooks | Redaction test passes |
| 4.5 | Batch load test on the development laptop | Throughput and peak memory recorded with the hardware named |

Phase 4 still does **not** make the system production-ready. Authentication, TLS, backups and
restore drills, a security review, and operation on real volumes remain open, and are listed in
the Phase 4 report.

### Phase 5: Model experiments and fine-tuning (training laptop; optional)

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 5.1 | **E13** GPU environment: Docker Desktop's WSL2 GPU support [V: INF-15], or native WSL2 CUDA [V: INF-17]; PyTorch and ONNX Runtime GPU checks | `nvidia-smi` and a tensor operation work; versions recorded |
| 5.2 | **E08** LiLT token classification (memory measured first; trained on CORD train plus synthetic and FATURA templates that are not in test) | Measured peak VRAM; per-field F1 versus the baseline on frozen test, with CIs |
| 5.3 | **E09** Donut: the published CORD fine-tune evaluated on CORD test as a zero-training reference; then fine-tuning only if memory allows | Same report format |
| 5.4 | **E10** Small VLMs, zero-shot, 4-bit (Qwen3-VL-2B/4B, Qwen3.5-2B/4B, granite-vision-4.1-4b), all outputs grounded | Grounding rate, silent-error rate, latency and VRAM |
| 5.5 | **E11** (optional) Fine-tune docTR recognition on invoice crops, aimed at digits and separators | Numeric-token accuracy versus the stock model |

Each experiment produces an `experiments/Exx/README.md` with: the question, setup, measured memory,
metrics with confidence intervals, error analysis, and a decision (adopt, reject, or more data
needed).

### Phase 6: Advanced document types and deployment

- More document types (credit notes, delivery notes); splitting PDFs that contain several
  documents; PO-to-invoice matching.
- More languages, chosen by dataset licenses (XFUND is non-commercial [V: DS-6]); flagging
  handwriting.
- Deployment: one VM with Compose, a reverse proxy with TLS and a body-size limit, authentication,
  backups. A GPU worker on another machine pulling from the same PostgreSQL queue becomes
  justified here, and only here.
- Threat model, dependency vulnerability scanning, a software bill of materials.

---

## K. Architecture decision records

Each ADR states the context, the alternatives, the decision, the rationale, the verified facts it
relies on, and the conditions for reconsidering it. All are **Proposed** until you approve them.

| ADR | Decision | Status |
|---|---|---|
| [0001](adr/0001-modular-monolith.md) | Modular monolith: one package, API and worker processes | Proposed |
| [0002](adr/0002-python-uv-cpu-first.md) | Python 3.12, uv, `src` layout, CPU-first with optional GPU extras | Proposed |
| [0003](adr/0003-canonical-ir-and-coordinates.md) | One canonical IR; normalized boxes in the upright page frame | Proposed |
| [0004](adr/0004-pdf-library.md) | pypdfium2 for PDFs; PyMuPDF excluded (AGPL) | Accepted (2026-10-21) |
| [0005](adr/0005-ocr-engine-strategy.md) | Tesseract as baseline; RapidOCR and docTR in a measured bake-off | Accepted (2026-10-21) |
| [0006](adr/0006-layout-and-tables.md) | Geometric heuristics first; Docling as an optional adapter | Proposed |
| [0007](adr/0007-candidates-resolver-extraction.md) | Extractors propose candidates; a deterministic resolver decides | Proposed |
| [0008](adr/0008-confidence-and-review-policy.md) | Engine confidence and field confidence kept separate; calibrated field confidence; rule-based policy first | Proposed (M-7 part accepted) |
| [0009](adr/0009-database-postgresql.md) | PostgreSQL 18 from Phase 1.6 | Accepted (2026-10-21; conditional on A-2) |
| [0010](adr/0010-job-queue.md) | PostgreSQL-backed job queue (Procrastinate); no Redis | Accepted (2026-10-21; subject to E12) |
| [0011](adr/0011-blob-storage.md) | Content-addressed local filesystem; no MinIO | Proposed |
| [0012](adr/0012-api-fastapi-pydantic.md) | FastAPI and Pydantic v2 | Proposed |
| [0013](adr/0013-schema-versioning-and-value-types.md) | Semantic versioning for schemas; money as decimal strings; ISO dates | Proposed |
| [0014](adr/0014-evaluation-harness.md) | Evaluation harness in the package; manifests and frozen test set; no DVC yet | Proposed |
| [0015](adr/0015-review-ui.md) | Server-rendered review UI inside the monolith | Accepted (2026-10-21) |
| [0016](adr/0016-local-llm-runtime.md) | Ollama as the optional LLM runtime, behind an adapter | Proposed |
| [0017](adr/0017-observability.md) | structlog JSON logs and Prometheus metrics; OpenTelemetry later | Proposed |
| [0018](adr/0018-project-location.md) | Separate repository outside MiniRewrite | Accepted (2026-10-21) |
| [0019](adr/0019-project-license-and-dependency-policy.md) | Apache-2.0 for DocuMind; no AGPL, non-commercial or restricted parts in the default install | Accepted (2026-10-21) |
| [0020](adr/0020-fine-tuning-model.md) | LiLT, not LayoutLMv3, for the fine-tuning milestone | Accepted (2026-10-21) |
| [0021](adr/0021-datasets-and-benchmark.md) | Dataset policy and bench-v0 composition | Accepted (2026-10-21) |
| [0022](adr/0022-containers-and-gpu.md) | Docker Compose for local development; GPU via Docker Desktop on WSL2, later | Proposed (M-11 part accepted) |

---

## L. Learning map

The papers listed with `PAP-` IDs were checked against arXiv on 2026-10-21 (see
[RESEARCH_NOTES.md](RESEARCH_NOTES.md#papers)). Classic references without an ID are cited from
the literature and were not re-checked in this session.

| Component | Concepts to understand | Read | Practical exercise |
|---|---|---|---|
| **OCR: detection vs recognition** | Detection finds *where* text is (segmentation maps, differentiable binarization, boxes or polygons). Recognition reads *what* a cropped line says (CNN+RNN with CTC loss, attention decoders, permuted autoregressive models). Their errors differ, so measure them separately. | Smith 2007, Tesseract overview [V: PAP-37]; CRNN [PAP-14]; DBNet [PAP-13]; EAST [PAP-15]; CRAFT [PAP-16]; PP-OCR [PAP-17]; PaddleOCR 3.0 report [PAP-18]; TrOCR [PAP-19]; PARSeq [PAP-20]. Docs: docTR's model list, which separates detection and recognition architectures [V: OCR-8]. | E01. Then run docTR detection with gold-box crops fed to recognition, and the reverse, to see which half causes your errors. |
| **Image preprocessing** | Orientation versus skew; rotation with border handling; global (Otsu) versus local (Sauvola) binarization; CLAHE; noise models; why preprocessing can *hurt* neural OCR | Sauvola & Pietikäinen 2000 (DOI 10.1016/S0031-3203(99)00055-2) [V: PAP-38]; Otsu 1979; Zuiderveld 1994 (CLAHE); OpenCV docs | E03. Implement projection-profile deskew yourself and compare it with a Hough-transform version. |
| **Layout and reading order** | Layout as object detection (DETR, RT-DETR); class taxonomies; XY-cut; why reading order matters for LLM input | DocLayNet [PAP-7]; PubLayNet [PAP-39]; LayoutParser [PAP-40]; DETR [PAP-34]; RT-DETR [PAP-30]; Docling report [PAP-8] | Implement recursive XY-cut on IR tokens; compare it with Docling's order on 10 pages. |
| **Table structure** | Detection versus structure recognition; spanning cells; borderless tables; GriTS versus TEDS | PubTabNet and TEDS [PAP-11]; PubTables-1M [PAP-10]; GriTS [PAP-12]; TableFormer [PAP-9] | E04. Write the GriTS metric from the paper and test it on hand-made grids. |
| **Rule-based extraction** | Label-value spatial relations; regular grammars for amounts and dates; locale ambiguity; why candidates beat single answers | Chargrid [PAP-36] (why 2-D position matters); SROIE competition report [PAP-29] | E02. Write rules on 10 templates and test on 40 unseen ones. Study what breaks. |
| **Layout-aware models (KIE)** | Token classification with BIO tags; 2-D position embeddings; text-only versus multimodal encoders; relation extraction for line items | LayoutLM [PAP-1]; LayoutLMv2 [PAP-2]; LayoutLMv3 [PAP-3]; LiLT [PAP-4]; BROS [PAP-35]; FUNSD [PAP-28]; CORD (OpenReview, NeurIPS 2019 workshop) [V: PAP-41] | E08 |
| **OCR-free and multimodal models** | Encoder-decoder image-to-sequence models; visual tokens and resolution; why grounding is hard | Donut [PAP-5]; Pix2Struct [PAP-6]; DocVQA [PAP-32]; PaddleOCR-VL [PAP-42] | E09, E10. Count image tokens for different DPIs and check them against the G.3 arithmetic. |
| **LLM structured output** | Constrained decoding: masking the next-token distribution with a grammar or schema; why "JSON mode" is not schema validation; prompt versioning | Willard & Louf 2023 (Outlines) [PAP-26]; Ollama structured outputs [V: RUN-1]; llama.cpp grammars [V: RUN-2] | E06. Log the share of outputs that are valid JSON without constraints versus with them. |
| **Fine-tuning on 8 GiB** | Memory anatomy (weights, gradients, optimizer, activations, logits); mixed precision; gradient checkpointing; LoRA; QLoRA | LoRA [PAP-24]; QLoRA [PAP-25]; Korthikanti et al. 2022 (activation memory, arXiv 2205.05198, not re-checked) | Predict the memory for E08 with the G.3 formula, then measure it. Explain the gap. |
| **Datasets and leakage** | Grouped splits; near-duplicates; label noise; licenses as engineering constraints | Kapoor & Narayanan [PAP-31]; DocILE [PAP-27]; the RVL-CDIP label-noise findings reported in RESEARCH_NOTES (DS-11) | Plant a deliberate template leak in a copy of the split and watch the metrics inflate. |
| **Evaluation and statistics** | Precision and recall with nulls; Hungarian matching; bootstrap confidence intervals; paired tests; the rule of three | ANLS from ST-VQA [PAP-33]; Koehn 2004 (paired bootstrap); Efron & Tibshirani 1993 | Implement the paired bootstrap; reproduce the ±11-point arithmetic in I.4 by simulation. |
| **Calibration and selective prediction** | Reliability; ECE; temperature, Platt and isotonic scaling; risk-coverage; conformal prediction | Guo et al. 2017 [PAP-21]; Geifman & El-Yaniv 2017 [PAP-22]; Angelopoulos & Bates [PAP-23] | E07. Fit isotonic and logistic calibrators; compare them on dev with a bootstrap. |
| **Production engineering** | Idempotency keys; at-least-once delivery; `SKIP LOCKED`; transactional migrations; content addressing; structured logging | PostgreSQL docs on `SKIP LOCKED` [V: INF-9]; Procrastinate docs [V: INF-7]; OWASP File Upload Cheat Sheet [V: INF-23] | E12. Kill the worker mid-job and prove that no job is lost or done twice. |

---

## M. Assumptions, open questions and decisions needing approval

### M.1 Assumptions to verify

| ID | Assumption | How to check | Blocks |
|---|---|---|---|
| A-1 | WSL2 with Ubuntu works on the development laptop | `wsl --status`; `wsl -l -v` | **Verified 2026-10-21:** Ubuntu 26.04 LTS on WSL2 ([ENVIRONMENT.md](ENVIRONMENT.md)) |
| A-2 | Docker (Desktop or Engine) is installed and allowed by this laptop's security policy | `docker run --rm hello-world` | **Verified 2026-10-21:** Docker Desktop 29.7.2 runs containers ([ENVIRONMENT.md](ENVIRONMENT.md)) |
| A-3 | The training laptop runs Windows 11 with WSL2, and its NVIDIA driver supports CUDA on WSL | `nvidia-smi` on Windows and inside WSL [V: INF-17] | Phase 5 |
| A-4 | Tesseract can be installed on this laptop despite the launcher restrictions (it runs as an external `.exe`) | Install and run `tesseract --version` | Phase 1.3; the fallback is to run it only in Docker or WSL |
| A-5 | A 4-bit file of Qwen3-4B is about 2.1–2.4 GiB (G.3) | Read the size of the downloaded file | E06 |
| A-6 | Qwen3-VL merges 2×2 patches into one token | Read its processor config | E10 arithmetic |
| A-7 | Your real documents are mostly English, Latin script, with European or US number formats | Your answer to Q-1 | Rules, benchmark |
| A-8 | One user, local only, no authentication needed before Phase 6 | Your confirmation | Phase 4 scope |

### M.2 Open questions

- **Q-1.** What documents do you actually have: how many, which countries, currencies and languages,
  scanned or digital? This decides whether invoices or receipts should come first, since public
  receipt data (CORD) is much easier to obtain than real invoice data.
- **Q-2.** Is the long-term goal a public portfolio repository, or might it become a commercial
  product? This affected how strict the license policy needed to be. M-2, approved on 2026-10-21,
  chose Apache-2.0, which keeps both paths open.
- **Q-3.** How much labeling time can you commit? Phase 1 needs about 60–100 labeled documents.
  That is an estimate; your speed will tell after the first ten.
- **Q-4.** Do you want PO-to-invoice matching eventually? If so, the PO schema should be designed
  with matching keys from the start.

### M.3 Decisions that needed your approval (all approved on 2026-10-21)

| ID | Decision | Options | My recommendation |
|---|---|---|---|
| **M-1** | **Where DocuMind lives** ([ADR-0018](adr/0018-project-location.md)) | (a) A separate sibling folder with its own Git repository, e.g. `Desktop\documind`. (b) Stay as `transformer/documind/` inside MiniRewrite's repository: MiniRewrite's Git would track it, and MiniRewrite's root `ruff check .` would lint its Python code with MiniRewrite's settings. Excluding it would mean editing MiniRewrite's `.gitignore` and `pyproject.toml`, which you are reviewing. (c) A monorepo holding both projects (restructures MiniRewrite). | **Approved 2026-10-21: (a).** The projects share nothing: different dependencies, lockfiles, CI and release cadence. Moved to `Desktop\documind` and initialized as a Git repository; nothing committed yet. |
| **M-2** | **DocuMind's own license and the dependency policy** ([ADR-0019](adr/0019-project-license-and-dependency-policy.md)) | Apache-2.0, MIT or AGPL-3.0 | **Approved 2026-10-21: Apache-2.0.** Most of the stack is Apache-2.0 or MIT, and it includes an explicit patent grant. The `LICENSE` file is not added yet. Consequence: no AGPL, non-commercial or field-of-use-restricted components in the default install. That excludes PyMuPDF, LayoutLMv2/v3, Qwen2.5-VL-3B, Surya and Marker weights, and MinerU. |
| **M-3** | PDF library | pypdfium2 or PyMuPDF | **Approved 2026-10-21: pypdfium2** (Apache-2.0 or BSD-3; PDFium BSD-style) [V: PDF-2]. Recorded in [ADR-0004](adr/0004-pdf-library.md). |
| **M-4** | First OCR engine | Tesseract, RapidOCR, docTR or PaddleOCR | **Approved 2026-10-21: Tesseract** for Phase 1, then the measured E01 bake-off. Recorded in [ADR-0005](adr/0005-ocr-engine-strategy.md). |
| **M-5** | Database from Phase 1.6 | PostgreSQL (needs Docker or a native install) or SQLite | **Approved 2026-10-21: PostgreSQL 18**, if A-2 holds. Otherwise SQLite for Phase 1 only, with the switch at Phase 1.6 as the trigger. Recorded in [ADR-0009](adr/0009-database-postgresql.md). |
| **M-6** | Job queue | Procrastinate, PgQueuer, a hand-written `SKIP LOCKED` table, or Redis-based | **Approved 2026-10-21: Procrastinate**, validated by E12. A hand-written table is the fallback, and educational. Recorded in [ADR-0010](adr/0010-job-queue.md). |
| **M-7** | Can any `inferred` value be auto-accepted? | None; or an allowlist of rules (e.g. a due date from "Net 30") | **Approved 2026-10-21: none in version 1.** Every inferred value goes to a reviewer until E07 shows a rule is safe. Recorded in [ADR-0008](adr/0008-confidence-and-review-policy.md). |
| **M-8** | Use of datasets with unclear or research-only terms (SROIE, DocILE) | Exclude; or local-only evaluation with no redistribution and no published model | **Approved 2026-10-21: local-only evaluation** for SROIE and DocILE: no redistribution, no published model. DocILE becomes usable once you have requested access and accepted its research terms yourself. **Excluded:** FUNSD and XFUND (non-commercial) from anything published. |
| **M-9** | Use your own real documents as a private test set | Yes or no | **Approved 2026-10-21: yes**, 20–40 documents. Kept in `var/`, never committed; their per-document reports are never committed either. |
| **M-10** | Review UI technology ([ADR-0015](adr/0015-review-ui.md)) | Server-rendered Jinja pages; Streamlit; a React single-page app | **Approved 2026-10-21: server-rendered.** No second toolchain, and it lives in the monolith. |
| **M-11** | WSL2 memory | Default 50% of Windows RAM; or a raised `memory` in `.wslconfig` | **Approved 2026-10-21: keep the default** until a measured run shows memory pressure. Recorded in [ADR-0022](adr/0022-containers-and-gpu.md). |
| **M-12** | Fine-tuning model ([ADR-0020](adr/0020-fine-tuning-model.md)) | LiLT (MIT) or LayoutLMv3 (CC BY-NC-SA 4.0) | **Approved 2026-10-21: LiLT.** |

---

## The five highest-risk decisions and how to test each one cheaply

"Risk" here means uncertainty times the cost of being wrong. Each of these decisions would be
expensive to reverse after Phase 2, and each has an experiment small enough to run in a day or two.

| # | Decision | Why it is risky | Smallest validating experiment | It passes if [R] |
|---|---|---|---|---|
| 1 | **The canonical IR and the "upright frame, normalized boxes" coordinate convention** ([ADR-0003](adr/0003-canonical-ir-and-coordinates.md)) | Every component and every stored evidence box depends on it. A wrong convention silently misplaces evidence, and changing it later means migrating stored data. | **E00**, on 5 synthetic invoices with known word boxes:<br>(a) **Pure geometry:** push the known boxes through the same rotate, 3° skew and scale transforms used to warp the image, then through the inverses.<br>(b) **End to end:** run orientation detection, deskew and Tesseract on the warped page; map its boxes back; compare them with Tesseract's boxes on the unwarped page. Comparing OCR boxes with OCR boxes matters, because OCR draws boxes around ink, not around the generator's font boxes.<br>Then draw the mapped boxes on the original pages for a visual check. | (a) IoU ≥ 0.99, which tests the math. (b) Median IoU ≥ 0.8 for matched words, with no box on the wrong page or in the wrong orientation; this tests skew-estimation error. |
| 2 | **A CPU-only OCR baseline (Tesseract) is good enough to build on** ([ADR-0005](adr/0005-ocr-engine-strategy.md)) | If CPU OCR is hopeless on your kind of scans, the CPU-first design is wrong, and everything downstream is tuned on bad input | **E01, reduced:** 30 pages (10 clean, 10 degraded synthetic, 10 real or CORD), transcribed at line level. Run Tesseract, RapidOCR and docTR on the development laptop's CPU. Measure numeric-token accuracy, CER and seconds per page. | At least one engine reaches a numeric-token accuracy you judge workable (suggested: ≥ 0.95 on clean pages) within a CPU budget you accept (suggested: ≤ 10 s per page). If none does, move GPU OCR into Phase 2. |
| 3 | **Rules first, with candidates and a resolver, as the extraction baseline** ([ADR-0007](adr/0007-candidates-resolver-extraction.md)) | If rules collapse on unseen layouts, Phase 1's baseline is meaningless and the LLM or fine-tuned path is needed sooner | **E02:** write rules for 4 header fields that FATURA labels (for example invoice number, date, total and tax; check its 24 classes first) while looking only at 10 FATURA templates; evaluate on 20 documents from 20 *other* templates. | Field F1 on unseen templates is clearly above zero, *and* the wrong-value rate stays low (suggested: ≤ 5%). That means rules miss values rather than invent them, which is what the review queue can absorb. |
| 4 | **Evidence grounding as the guard against invented values** ([ADR-0007](adr/0007-candidates-resolver-extraction.md), [ADR-0008](adr/0008-confidence-and-review-policy.md)) | The safety story for any generative extractor rests on "an unlocated value is never auto-accepted". If grounding often matches the wrong region (common amounts such as `100.00`), it gives false comfort. | **E05:** take the gold values of 30 documents and run only the linker. Measure how often it finds the correct region, the wrong one, or none. Repeat with deliberately perturbed values (one digit changed) to measure false grounding. | Correct-region rate ≥ 0.95 on gold values; perturbed values ground to a real region ≤ 2% of the time |
| 5 | **A calibrated review policy can keep silent errors low with the data we will have** ([ADR-0008](adr/0008-confidence-and-review-policy.md)) | Thresholds fitted on too little data look safe on dev and fail on new suppliers. I.4 showed that proving ≤ 1% needs about 300 error-free auto-accepted documents. | **E07, reduced:** on bench-v0 dev, fit isotonic and logistic calibrators with *template-grouped* cross-validation; plot risk-coverage with bootstrap bands; compute the rule-of-three bound at the chosen threshold. | The honest bound at a useful coverage is acceptable to you. If not, the decision is to keep the conservative rule-based policy longer and label more, not to lower the bar. |

The suggested thresholds in the last column are starting points for your judgment, not targets
from any published benchmark.

---

*End of the proposal. As the spec asks, nothing beyond this document and its companion files has
been produced. Application code starts only after your review.*
