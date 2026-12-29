# DocuMind engineering roadmap

**Baseline:** `main` at merge commit `adaf004` (2026-11-14)  
**Purpose:** move DocuMind from a substantial local engineering prototype to a verifiably reliable, maintainable, controlled document-processing service.

This roadmap is deliberately ordered by risk. It does not assume that adding more models, agents, services or infrastructure will improve the product. Each stage has an exit condition. Do not start later-stage work just because an earlier stage is taking longer.

## Executive assessment

DocuMind already has a meaningful end-to-end pipeline: ingestion, PDF/text-layer checks, OCR, extraction, deterministic validation, confidence gates, human review, persistence, jobs, accounts and audit events. The reliability remediation merged on 2026-11-14 addresses important defects in blob lifecycle concurrency, extraction fingerprinting and authentication configuration.

That does **not** establish production readiness.

The current evidence has important limits:

- The remediation report records 671 passing tests and one skipped test on its remediation worktree. CI has not yet reproduced that result from a clean GitHub runner.
- The real benchmark test splits report zero accepted documents for bench-real (200 documents) and bench-wild (100 phone receipts). Zero accepted-wrong in those splits is not evidence of safe autonomous acceptance when coverage is zero.
- OCR receipts remain review-only because a sufficiently reliable confidence bar has not been established.
- The LiLT tagger is not trained or deployed.
- The remediation report says its production stack verification was not run; latest reliability fixes need deployment verification.
- The repository's own report identifies remaining supplier-memory query growth, missing indexes, incomplete production verification and migration coordination.

**Current product position:** suitable for engineering development and demonstrations; a controlled pilot may be appropriate only with human review and an explicit operational runbook. Do not market or operate it as unattended autonomous invoice/receipt processing until the evidence gates below are met.

## Priority order

| Priority | Workstream | Why it comes first | Exit evidence |
|---|---|---|---|
| P0 | CI and merge discipline | Prevent regressions and establish a reproducible baseline | Required green CI on PRs; full suite and lint run on clean runner |
| P0 | Migration and production verification | Reliability fixes do not protect production until safely deployed | One migration head; backup/restore evidence; production verification and clean fsck |
| P1 | Extraction quality and evaluation | The product's central value is correct fields with honest acceptance | Frozen real holdout, measured field quality, acceptance coverage and accepted-wrong bounds |
| P1 | Review and correction data loop | Human corrections should improve future evaluation/training without contaminating holdouts | Traceable approved corrections, deduplication, dataset versioning and leakage controls |
| P1 | Performance and database scale | Existing known query scans grow with reviewed data | Query plans and benchmark show bounded/acceptable latency; indexes justified by measurements |
| P2 | Security and operational maturity | Protect documents, identities, backups and service availability | Threat model, restore drill, monitoring, access tests and incident/rollback runbooks |
| P2 | Model improvement | Only after reliable baselines identify the actual bottleneck | A model change beats baseline on frozen unseen data without safety regression |
| P3 | Distribution and productization | Packaging and customer-facing deployment are premature before quality gates | Reproducible release, supported deployment, license and compatibility policy |

---

## Stage 0 — CI foundation and repository discipline

**Priority:** P0  
**Target:** first engineering task

### Work

1. Add GitHub Actions on pushes and pull requests targeting `main`.
2. Install Python from `.python-version` and dependencies using `uv sync --locked --group dev`.
3. Run Ruff formatting check and lint.
4. Run the complete pytest suite against PostgreSQL 18 and a real Tesseract installation.
5. Upload JUnit results even when tests fail.
6. Confirm the workflow passes on a clean GitHub runner before making it a required branch check.
7. Protect `main`: require pull requests and the successful CI check; prohibit force pushes. Keep deployment separate from CI.
8. Keep PRs focused; never combine unrelated migrations or large refactors with a reliability fix.

### Acceptance criteria

- [ ] CI runs on pull requests and pushes to main.
- [ ] `uv sync --locked --group dev` succeeds from the committed lockfile.
- [ ] Ruff format and lint pass.
- [ ] Unit, PostgreSQL integration, API and OCR engine tests run, not silently skipped due to missing dependencies.
- [ ] Test report is available as a workflow artifact.
- [ ] A deliberately failing test makes the workflow fail.
- [ ] Branch protection is enabled only after the actual check name is observed and a successful run is confirmed.

### Notes

The initial workflow is intended to reproduce the repository's documented full test command. It is not a deployment workflow. Review action versions and update them deliberately; do not blindly add third-party actions.

---

## Stage 1 — Safely land and verify reliability remediation

**Priority:** P0  
**Target:** immediately after CI foundation

### Known changes already merged

- Blob lifecycle locking and transactional file lifecycle handling (ADR-0068).
- Extraction fingerprint records to reduce incorrect result reuse across model/configuration changes (ADR-0069).
- Authentication configuration fails closed and production configuration is validated (ADR-0070).

### Required work

1. Inspect current migration graph with `alembic heads` and `alembic history`.
2. Confirm the repository's actual migrations. The remediation report described a separate, uncommitted live-list migration 0006 and migration 0007's dependency note. Do not assume that local work exists or blindly rewrite history. If migration 0006 is later introduced, reconcile it with 0007 and test upgrade from a database at the previous released revision.
3. Run migration upgrade and downgrade tests against a disposable PostgreSQL database.
4. Back up production database and blob storage before deployment. Verify the backup is readable and document recovery steps.
5. Deploy the exact reviewed commit; record commit SHA and image digest.
6. Run `scripts/verify_prod.py`, `admin fsck`, and inspect application/worker logs.
7. Verify authentication is enabled, invalid auth configuration prevents startup, API exposure is limited, and backups are stored off-machine.
8. Verify an upload, extraction, review, approval and deletion lifecycle using a non-sensitive test document.
9. Verify the stored fingerprint and worker/API fingerprint mismatch behavior.
10. Record deployment outcome and rollback image/commit.

### Acceptance criteria

- [ ] One Alembic head.
- [ ] Upgrade from the current deployed revision succeeds on a restored copy.
- [ ] Backup and restore drill documented with measured recovery time.
- [ ] Production verification script passes all applicable checks.
- [ ] `fsck` reports clean after test lifecycle.
- [ ] No secrets or document values appear in logs.
- [ ] Rollback procedure has been tested or rehearsed.

**Do not claim production-ready just because CI passes.**

---

## Stage 2 — Establish an honest extraction-quality baseline

**Priority:** P1  
**Target:** before model experimentation

### First principle

Separate three questions:

1. **Extraction correctness:** did the system read the right value?
2. **Decision correctness:** did the system correctly decide accept, review or retake?
3. **Operational coverage:** how many documents can be processed without human intervention?

A system that reviews every document can have zero accepted-wrong documents and still provide little automation value.

### Dataset discipline

- Freeze versioned train, calibration and test manifests.
- Split by supplier/source/layout, not merely random pages or documents, to measure generalization.
- Keep test labels out of prompt tuning, thresholds, rules, supplier memory and training.
- Deduplicate near-identical documents across splits.
- Record document type, source, supplier group, scan/photo quality, language, page count and extraction path.
- Preserve a blind test set; changes to it require a documented new benchmark version.
- Include a representative production-like sample, not only CORD/FATURA or synthetic invoices.
- Report sample counts and confidence intervals. Small samples cannot substantiate very low error-rate claims.

### Metrics required for every benchmark

| Metric | What it answers |
|---|---|
| Exact field accuracy by field | Are supplier, number, date, tax and totals correct? |
| Numeric token accuracy | Are amounts and identifiers read exactly, including decimal separators/signs? |
| Document-level exact match | Are all required fields correct together? |
| Accepted-wrong rate | How often does the system silently accept an incorrect document? |
| Acceptance coverage | What fraction of documents are accepted automatically? |
| Review rate | What fraction need a person? |
| Retake rate | What fraction are unusable images? |
| Calibration error / reliability curve | Does confidence correspond to observed correctness? |
| Results by domain and subgroup | Which document types, suppliers and image conditions fail? |
| Latency and cost per document | Can the pipeline run economically at expected volume? |

### Work sequence

1. Re-run existing frozen benchmarks from a clean environment and reconcile README, KNOWLEDGE and ADR figures.
2. Audit ground-truth quality and annotation policy, especially FATURA arithmetic and supplier labels.
3. Produce per-field and per-domain confusion/error reports.
4. Analyze failures by pipeline stage: ingestion, text layer, OCR, layout, extraction, normalization, validation, confidence and decision.
5. Prioritize the largest measured error source.
6. Only then change OCR, extraction rules, supplier matching, calibration or model architecture.
7. Evaluate every change on the same frozen test and a separate unseen supplier/layout holdout.

### Acceptance criteria

- [ ] Benchmark manifest and label provenance are versioned.
- [ ] No train/calibration/test leakage.
- [ ] All reported metrics include denominators.
- [ ] Accepted-wrong and coverage are reported together.
- [ ] Confidence claims include uncertainty bounds and enough accepted examples.
- [ ] No domain is automatically accepted unless its safety bar is demonstrated on held-out real data.

**Do not use a target such as 0.5% accepted-wrong as a claim until the sample size and confidence interval support it.**

---

## Stage 3 — Extraction and OCR improvements

**Priority:** P1  
**Target:** driven by Stage 2 failure analysis

Investigate in this order, only when the baseline demonstrates the need:

1. **Numeric fields and identifiers:** invoice number, tax number, dates, subtotal, tax, total, currency, negative values and decimal/thousands separators.
2. **Supplier resolution:** aliases, legal names, unseen suppliers, fuzzy match ambiguity and first-document behavior.
3. **Line items:** row segmentation, multi-line descriptions, quantity × unit price, tax and totals.
4. **Document type and multi-document boundaries:** invoice, credit note, receipt, delivery note and mixed PDFs.
5. **Phone photos:** blur, glare, perspective, folds, shadows, low light, cut-off and retake decisions.
6. **Multilingual documents:** language detection, OCR language packs and locale-specific dates/numbers.
7. **Confidence calibration:** per-field and per-domain thresholds; monitor drift and abstain when evidence is insufficient.

### LiLT / learned model decision

The LiLT tagger is currently untrained. Do not train it merely to check a box.

Before training:
- establish a labelled dataset and annotation guide;
- check dataset/model licenses;
- define a layout-aware baseline;
- split by supplier/layout and prevent leakage;
- measure CPU inference time and memory;
- compare against existing deterministic/OCR pipeline;
- require a measurable gain on the blind test without increasing accepted-wrong rate.

If it does not outperform the baseline, do not ship it.

### Acceptance criteria

Every proposed improvement must include:
- a failure example from the current baseline;
- a hypothesis explaining why the change should help;
- a targeted regression test;
- before/after metrics on the frozen benchmark;
- subgroup regression analysis;
- runtime/memory impact;
- a rollback path.

---

## Stage 4 — Human review and feedback data loop

**Priority:** P1

### Work

1. Ensure every correction has reviewer identity, timestamp, original machine value, corrected value and reason.
2. Keep the original extraction immutable; corrections remain separate review data.
3. Export only approved, traceable corrections.
4. Deduplicate records and document how conflicting corrections are resolved.
5. Create dataset snapshots with source extraction IDs, schema version and label provenance.
6. Prevent test-set documents and supplier leakage from entering training or calibration.
7. Add reviewer disagreement and correction-frequency analysis.
8. Feed reviewed data into training/calibration only through a documented, versioned process.

### Acceptance criteria

- [ ] Every label can be traced to a review event and source document.
- [ ] No unapproved or deleted document enters training exports.
- [ ] Dataset snapshots are reproducible.
- [ ] Test data is excluded by explicit manifest checks.
- [ ] Corrections can be audited and retracted from future dataset versions.

---

## Stage 5 — Database and performance engineering

**Priority:** P1

The remediation report identifies supplier memory loading all confirmed results per job and missing indexes on `extractions(review_status)` and `extractions(page_image_sha256)`.

### Work

1. Capture `EXPLAIN (ANALYZE, BUFFERS)` for supplier memory, deletion/reference checks, extraction listing and review queue.
2. Measure query time and memory at realistic row counts.
3. Change supplier memory query to fetch only required JSON paths/columns.
4. Add indexes only where query plans and workload justify them.
5. Benchmark fsck and deletion with shared blobs, large documents and many extractions.
6. Define queue backlog, retry, stuck-job and worker concurrency behavior.
7. Measure OCR and full-pipeline latency at p50/p95/p99.
8. Set realistic resource limits for API, worker, OCR subprocesses and uploads.

### Acceptance criteria

- [ ] Baseline and post-change query plans saved.
- [ ] No unbounded full-history read in the hot path without a justified limit.
- [ ] Index write/storage overhead measured.
- [ ] Performance tested with representative volume, not only a laptop demo.
- [ ] No correctness or concurrency regression.

---

## Stage 6 — Security, privacy and operational maturity

**Priority:** P2

### Security

- Threat model: hostile PDFs/images, decompression bombs, parser escapes, upload abuse, SSRF/model endpoints, authentication/session theft, CSRF/origin, privilege escalation, secrets and supply chain.
- Review dependency and container vulnerabilities.
- Pin production image versions/digests and define update cadence.
- Verify least-privilege service accounts and filesystem permissions.
- Check API rate limits, upload size limits and resource exhaustion behavior.
- Review retention, deletion, backups and legal/privacy obligations for invoice data.
- Never commit secrets, real invoices or customer data.

### Operations

- Structured logs with document values and PII redacted.
- Metrics: job success/failure/retry, queue age, processing latency, OCR path, accept/review/retake rates and storage health.
- Alerts for worker down, queue backlog, failed backups, disk pressure and repeated extraction failures.
- Off-machine encrypted backups and scheduled restore drills.
- Document incident response, data deletion, migration, rollback and recovery procedures.
- Track production model/configuration fingerprints and benchmark drift.

### Acceptance criteria

- [ ] Security review has findings, owners and closure evidence.
- [ ] Restore drill is successful.
- [ ] Alerts have been tested.
- [ ] Operational runbooks are usable by someone other than the author.
- [ ] Production configuration and image versions are recorded.

---

## Stage 7 — Release and distribution

**Priority:** P3

Only after quality, reliability and operational gates pass:

- Add a proper Apache-2.0 LICENSE file consistent with the existing decision and third-party model/data licenses.
- Define supported Python, PostgreSQL, OS and OCR versions.
- Build and scan immutable release images.
- Add versioned release notes and database migration policy.
- Test installation from a clean machine.
- Document upgrade, backup, rollback and data export.
- Define customer deployment and support boundaries.

---

## Definition of ready

DocuMind can be called **ready for a controlled human-reviewed pilot** only when:

- [ ] CI is green and required on PRs.
- [ ] Latest reliability fixes are deployed and production-verified.
- [ ] Backups and restore have been tested.
- [ ] Every document decision is explainable and reviewable.
- [ ] Real held-out data has representative coverage.
- [ ] Accepted-wrong rate and coverage are reported with adequate statistical support.
- [ ] Unsupported domains abstain to human review.
- [ ] Monitoring and incident/rollback procedures exist.

DocuMind can be called **ready for unattended automation in a specific document domain** only when that domain independently meets a pre-agreed accepted-wrong risk target with sufficient sample size, representative holdout data, confidence bounds, drift monitoring and a human fallback. Readiness is domain-specific; success on text invoices does not establish success on receipts or phone photos.

## Working rules

1. No rewrite without evidence that the current design is the bottleneck.
2. No new model without a baseline and blind test.
3. No benchmark number without its denominator and dataset provenance.
4. No confidence claim without calibration evidence.
5. No production claim without deployment verification.
6. No migration merge without checking the Alembic graph and testing upgrade from the deployed revision.
7. One focused PR per concern; green CI before merge.
8. Every bug fix includes a regression test.
9. Every optimization includes a before/after measurement.
10. Preserve a working main branch and a documented rollback path.

## Suggested first four weeks

| Week | Main objective | Deliverable |
|---|---|---|
| 1 | CI, migration review, reliability deployment verification | Green CI, migration graph report, deployment verification record |
| 2 | Reproduce and reconcile benchmark baselines | Versioned benchmark report with per-field and coverage metrics |
| 3 | Fix the largest measured extraction failure | One focused improvement PR with regression and benchmark evidence |
| 4 | Review-data and performance bottleneck | Dataset lineage plan, query plans and prioritized performance PR |

This is a sequencing proposal, not a promise that every stage fits the calendar. If Stage 1 reveals a migration or deployment blocker, the schedule moves; do not skip the safety work to meet a date.
