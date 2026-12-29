# Architecture decision records

One decision per file. Each record states the context, the alternatives, the decision, the
rationale, the verified facts it depends on (IDs from [RESEARCH_NOTES.md](../RESEARCH_NOTES.md)),
and the conditions under which to reconsider it.

**Status values:** `Proposed` (waiting for your review), `Accepted`, `Superseded by ADR-xxxx`,
`Rejected`. On 2026-10-21 you accepted ADR-0004, 0005, 0009, 0010, 0015, 0018, 0019, 0020 and 0021. You also
accepted one part each of ADR-0008 (decision M-7) and ADR-0022 (decision M-11). The remaining
records are **Proposed**: they were not among the section M.3 decisions, and are still open for
your review.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with API and worker processes | Proposed |
| [0002](0002-python-uv-cpu-first.md) | Python 3.12, uv, `src` layout, CPU-first | Proposed |
| [0003](0003-canonical-ir-and-coordinates.md) | Canonical IR and the coordinate convention | Proposed |
| [0004](0004-pdf-library.md) | pypdfium2; PyMuPDF excluded | Accepted |
| [0005](0005-ocr-engine-strategy.md) | Tesseract baseline, then a measured bake-off | Accepted |
| [0006](0006-layout-and-tables.md) | Heuristic layout and tables first; Docling optional | Proposed |
| [0007](0007-candidates-resolver-extraction.md) | Candidates plus a deterministic resolver | Proposed |
| [0008](0008-confidence-and-review-policy.md) | Separate confidences; calibrated field confidence; review policy | Proposed (M-7 part accepted) |
| [0009](0009-database-postgresql.md) | PostgreSQL 18 | Accepted (conditional on A-2) |
| [0010](0010-job-queue.md) | PostgreSQL-backed job queue | Accepted (validated by E12, 2026-10-22) |
| [0011](0011-blob-storage.md) | Content-addressed local filesystem | Proposed |
| [0012](0012-api-fastapi-pydantic.md) | FastAPI and Pydantic v2 | Proposed |
| [0013](0013-schema-versioning-and-value-types.md) | Schema versioning and value types | Proposed |
| [0014](0014-evaluation-harness.md) | Evaluation harness and frozen test set | Proposed |
| [0015](0015-review-ui.md) | Server-rendered review UI | Accepted |
| [0016](0016-local-llm-runtime.md) | Ollama as the optional LLM runtime | Proposed |
| [0017](0017-observability.md) | structlog and Prometheus | Proposed |
| [0018](0018-project-location.md) | Separate repository outside MiniRewrite | Accepted |
| [0019](0019-project-license-and-dependency-policy.md) | Apache-2.0 and a dependency license policy | Accepted |
| [0020](0020-fine-tuning-model.md) | LiLT for the fine-tuning milestone | Accepted |
| [0021](0021-datasets-and-benchmark.md) | Dataset policy and bench-v0 | Accepted |
| [0022](0022-containers-and-gpu.md) | Docker Compose; GPU via Docker Desktop on WSL2 later | Proposed (M-11 part accepted) |
| [0023](0023-multiview-ocr-consensus.md) | Multi-view OCR consensus with a small engine (amended after E15/E17) | Proposed |
| [0024](0024-photo-pipeline-and-readability.md) | Photo pipeline with an accept / review / retake verdict | Proposed |
| [0025](0025-line-items-required-for-acceptance.md) | Unverified line items send the document to review | Accepted |
| [0026](0026-ocr-document-numbers-reviewed.md) | Document numbers read by OCR always go to review, until a per-supplier check exists | Accepted |
| [0027](0027-document-number-required.md) | The document number is a required field | Accepted |
| [0028](0028-tesseract-plus-rapidocr-default.md) | Tesseract + RapidOCR (vote weight 2) is the default OCR setup | Accepted |
| [0029](0029-text-layer-trust-check.md) | A PDF's text layer is checked against the rendered page before it is trusted | Accepted |
| [0030](0030-parser-sandbox.md) | Files are parsed in a sandbox child process, renders are size-guarded, jobs are capped at 3 runs | Accepted |
| [0031](0031-document-types-and-schemas-1-0.md) | Documents are routed by type; output follows versioned schemas 1.0 | Accepted |
| [0032](0032-small-local-llm.md) | A small local LLM (Qwen3.5-2B) fills gaps the rules leave, never confirming itself | Accepted |
| [0033](0033-unreadable-values-and-partial-payments.md) | An unreadable printed value and a partial payment go to review | Accepted |
| [0034](0034-human-review-and-audit.md) | Human review edits values beside the machine's, under optimistic locking, with an append-only audit | Accepted |
| [0035](0035-data-lifecycle.md) | Documents can be deleted completely, retention is optional, and fsck checks the store | Accepted |
| [0036](0036-observability.md) | Metrics from the database, JSON logs that never carry document content, verified runbooks | Accepted |
| [0037](0037-confidence-threshold-and-frozen-test.md) | Fields below 0.925 calibrated confidence go to review; the frozen test is run once | Accepted |
| [0038](0038-every-page-and-splitting.md) | Every page of a PDF is read, and a file can hold several documents | Accepted |
| [0039](0039-credit-and-delivery-notes.md) | Credit notes and delivery notes are document types of their own | Accepted |
| [0040](0040-bench-v1.md) | bench-v1: a new frozen benchmark for every document type, with held-out layouts | Accepted |
| [0041](0041-recalibration-for-phase-6.md) | Field confidence retrained for every document type; tampered layers left to the cross-check | Accepted |
| [0042](0042-deployment-on-this-laptop.md) | Deployment on this laptop: accounts, HTTPS through Caddy, a separate production stack | Accepted |
| [0043](0043-security-basics.md) | Security basics: threat model, vulnerability scans, SBOM, pinned supply chain | Accepted |
| [0081](0081-pen-marks-block-approval.md) | A pen mark must be answered before approval | Accepted |
| [0080](0080-pen-marks.md) | A value somebody drew on is not accepted from the text layer | Accepted |
| [0079](0079-llm-amounts-must-add-up.md) | An amount the LLM filled is withdrawn when the arithmetic fails | Accepted |
| [0078](0078-supplier-name-layouts.md) | The supplier is not the logo and not the buyer; no position memory | Accepted |
| [0077](0077-start-doctor-learning.md) | `start`, `doctor` and `import`; lite by default for new installations; reviews become a report and a benchmark | Accepted |
| [0076](0076-lighter-image-and-api.md) | A smaller image, an API without the reading code, and less loaded per document | Accepted |
| [0075](0075-safe-reprocessing.md) | Changed code reads a file again; automatic accepts pass the approval checks; `admin requeue` for failed or lost work | Accepted |
| [0074](0074-german-and-french-invoices.md) | German and French invoices are read, and always go to review | Accepted |
| [0073](0073-underscores-and-column-headings.md) | An underscore inside a word does not end it; a money column's heading is not a label | Accepted |
| [0072](0072-discrepancies-block-approval.md) | Evidence of a misread (row notes, re-read votes, uncheckable sums) becomes a rule-based discrepancy with candidates; line items become editable; an open critical discrepancy blocks approval on the server | Accepted |
| [0071](0071-platform-independent-hashes-and-rendering.md) | One manifest hash (LF content) and one page rendering (PDFium's built-in fonts) on every platform: the frozen splits failed their check on Linux, and Windows rendered unembedded standard fonts differently from production | Accepted |
| [0070](0070-auth-configuration-fails-closed.md) | A wrong DOCUMIND_AUTH stops start-up instead of turning sign-in off; DOCUMIND_ENV=production requires accounts, an https:// origin, Secure cookies, a non-development database password and a strong API key | Accepted |
| [0069](0069-extraction-fingerprint.md) | The extraction fingerprint identifies the learned files, OCR versions and data, the tagger's files and the LLM's served model, and is stored with each extraction (migration 0007) | Accepted |
| [0068](0068-blob-lifecycle-advisory-lock.md) | Files and the rows that point to them are kept in step by a PostgreSQL advisory lock per content hash; a file is removed only when, under the lock, nothing refers to it | Accepted |
| [0067](0067-tagger-cross-fitted-for-receipts.md) | Phase 5: the tagger is trained three times (all of CORD train, and each half), so its agreement with the rules can be tested honestly as evidence for a receipt bar; agreement becomes a note and a confidence feature; the tagger loads once, behind a lock | Proposed |
| [0066](0066-receipts-stay-reviewed.md) | Receipts stay reviewed: all 799 CORD train receipts prove no 0.5% bar (best 0.84%; a receipt-only model 0.89%), and the refit would cost invoices their bar, so the model stays; phone retakes are justified (43% of fields right vs 68% for reviewed) | Accepted |
| [0065](0065-fatura-arithmetic-is-random.md) | FATURA's printed arithmetic and dates are random (0 of 510 gold invoices add up; 49% due before issue): the rules stay; FATURA cannot measure acceptance | Accepted |
| [0064](0064-ocr-identifier-check-and-supplier-memory.md) | OCR'd identifiers pass when both engines read them identically and they are identifier-shaped, proven for invoice OCR (623 passing, 0 wrong, bound 0.48%); a supplier memory from confirmed documents lifts known names (406 right, 0 wrong) and flags duplicates; bench-v1 dev 105 → 109 accepted, 0 wrong | Accepted |
| [0063](0063-real-test-splits-result.md) | The bench-real and bench-wild test splits, run once: 300 real documents, 0 accepted wrong (0 accepted); FATURA F1 0.976, CORD 0.529, phone receipts 0.581; confidence AUROC 0.955, 0.6% wrong among kept on bench-real | Accepted |
| [0062](0062-honest-confidence-on-real-documents.md) | Field confidence learns from real CORD and FATURA train data, with seen-agreement and second-engine features, and proves a bar per domain (text layer 0.9952, invoice OCR 0.9926; receipts unproven, so reviewed); bench-real dev AUROC 0.74 → 0.91 | Accepted |
| [0061](0061-tagger-on-onnx.md) | The tagger runs on ONNX Runtime with `tokenizers`, no PyTorch in production; export self-checked against PyTorch (base LiLT: 278 ms/page against 449; int8 not trusted yet) | Accepted |
| [0060](0060-no-learned-blur-check.md) | No blur retake: blurring 40 CORD train photos up to 0.15 character heights, reading stays 85% right and no measure finds bad photos above AUROC 0.73 (bar 0.85) | Accepted |
| [0059](0059-readability-learned-from-cord.md) | Unreadable numbers judged by seen agreement (views that missed a word abstain), threshold 0.79 learned on 200 CORD train photos; retakes on real photos fall, synthetic blur now goes to review | Accepted |
| [0058](0058-unreadable-numbers-yield-to-arithmetic.md) | "Numbers unreadable" yields to the arithmetic like a cut-off photo: review, never accept (on real photos uncertain amounts are 93% right) | Accepted |
| [0057](0057-receipt-supplier.md) | A receipt's shop name is the first name-like line above its contact lines (bench-wild supplier 22 → 27 of 100) | Accepted |
| [0056](0056-cut-but-complete.md) | A cut-off photo whose total the arithmetic confirms goes to review, not retake; never accepted | Accepted |
| [0055](0055-narrow-text-routing.md) | Receipts routed by their narrow text, threshold learned from CORD/FATURA train (54 characters; bench-wild 17 → 84, CORD 0 → 80 routed) | Accepted |
| [0054](0054-dates-glued-and-unlabelled.md) | Dates with a glued label, and the one date on a page (bench-wild dates 6 → 38 of 43, 0 wrong) | Accepted |
| [0053](0053-bench-wild-baseline.md) | bench-wild: 100 real phone photos of receipts (WildReceipt, local evaluation only); baseline micro F1 0.48, 0 accepted wrong | Accepted |
| [0052](0052-proposer-contract.md) | One contract for every model that proposes values: grounded on page words, parsed by the rules' parsers, never self-confirming (snapshot of 150 unchanged) | Accepted |
| [0051](0051-supplier-contact-block.md) | Supplier name from the line above contact lines; titles and contact keys learned from FATURA train (dev supplier 17 → 25 of 40, 0 accepted wrong) | Accepted |
| [0050](0050-item-name-edges.md) | Item names trimmed at their edges on learned evidence (column gap, OCR agreement, real edge symbols) and leading quantities (E25 names 1,077 → 1,139; CORD dev 6 → 64 of 142; 0 right→wrong) | Accepted |
| [0049](0049-learned-item-name-correction.md) | Item names: a learned noisy-channel corrector (CORD train + SCOWL), margin fitted on bench-real dev; supplier names left out (E25 names 1,068 → 1,077, 0 right→wrong) | Accepted |
| [0048](0048-learned-labels-and-adjustments.md) | Labels learned from CORD train (40 phrases, guarded) and service charge / discount in R-ARITH-002 (dev F1 0.812 → 0.818) | Accepted |
| [0047](0047-phase5-kit-lilt-tagger.md) | The Phase 5 kit: a LiLT word tagger that proposes, rules that decide | Accepted |
| [0046](0046-bench-real-dev-fixes.md) | Four CPU fixes from bench-real dev: scans, whole-unit currencies, labels, CORD sub-items (dev F1 0.711 → 0.810) | Accepted |
| [0045](0045-bench-real.md) | bench-real: CORD and FATURA, the Phase 5 baseline; dev as is: 0 accepted, 0 accepted wrong, F1 0.71 | Accepted |
| [0044](0044-bench-v1-test-result.md) | The bench-v1 test split, run once: 0 of 99 accepted wrong; held-out layouts F1 0.70, all reviewed | Accepted |

To add a record, copy [0000-template.md](0000-template.md).
