# Test coverage gaps

Commit `7fb08d4`.

## Measured results

| Run | Where | Result |
|---|---|---|
| Full suite | Windows; real PostgreSQL 18 and Tesseract 5.5.0 | 759 passed, 6 skipped, 0 failed |
| Full suite | Linux CI, run 43689161000 | 760 passed, 5 skipped, 0 failed |

Line coverage was not measured: there is no coverage tool in the dev group. This document is about behaviour, not percentages.

**Tests that run nowhere:** the ONNX tagger tests (they need the `train` extra) and the Phase 5 kit test. No pipeline exercises the trained-tagger path, which is acceptable while the tagger is untrained.

## What the suite does well

- **Behaviour, not just execution.** Tests assert outcomes against real PostgreSQL and real OCR, not mocks of them. Decisions, events, versions, files and fsck results are checked.
- **Concurrency is tested with real connections:** the blob lifecycle races (ADR-0068) and optimistic locking.
- **Configuration that fails closed** (ADR-0070), hostile files, sandbox limits, and frozen-manifest integrity on every platform (ADR-0071).
- **The verification engine** has 27 unit tests and an API database suite.

## Gaps on critical paths

Each row is a behaviour that matters financially or for security, has no test today, and should get the test named here. The finding is in [FULL_APPLICATION_AUDIT.md](FULL_APPLICATION_AUDIT.md).

| Critical path | Missing test | Finding |
|---|---|---|
| A worker re-run on a reviewed or approved extraction | Approve, run `run_extraction` again with a different pipeline result: `result`, `version` and `review_status` unchanged | F-01 |
| A worker re-run after an error on an approved row | Same, with the second run raising (`final_try=False`): `result` kept | F-01 |
| Text-layer amounts that differ only in punctuation or sign | `cross_check` flags `12340.0` against `1234.00`, and `-1,000.00` against `1,000.00` | F-02 |
| A hidden text layer scaling every amount | Synthetic PDF with an overlaid text layer ×10: not accepted (engine test) | F-02 |
| Mixed PDFs (text page plus scanned page) | `with_review` never relaxes the decision; a mixed PDF with an unreadable scan page is not accepted | F-03 |
| Review re-check with printed adjustments | R-ARITH-002 in `recheck` agrees with extraction for a service charge and a discount | F-04 |
| Retyping the machine's value | `"370"` against machine `"370"` is a confirmation; `lost_decimal` stays open without a note | F-07 |
| One person resolving, overriding and approving | With separation of duties on: 403 (needs R-10) | F-08 |
| The audit trail against privileged statements | As the app role: `SET documind.purge` plus DELETE fails; TRUNCATE fails | F-09 |
| `fsck --repair` and audit events | Dangling events are reported, not deleted | F-10 |
| Retention of approved records | `purge_older_than` keeps approved documents within the financial retention period | F-11 |
| What an approval covered | The approve event carries a hash of the effective values; overrides naming rules that did not fail give 422 | F-12 |
| Lost or stuck jobs | `defer` raising then a re-upload: recoverable; `put_bytes` raising: row ends `failed`, not `running` | F-13 |
| "Latest reading" after a reprocess | Overview sums one reading only; an approved earlier reading stays approved | F-14 |
| Live-list limits | Many streams leave `/healthz` responsive; a stream ends after sign-out | F-15 |
| Sign-in under load | Parallel sign-ins stay within the memory limit; a lock is logged | F-16 |
| The redirect after sign-in | `/\evil.example`, `/%09/evil.example` and `https://…` resolve to `/` (a small JS test, run with node in CI) | F-17 |
| The production Caddy configuration | `caddy adapt` in CI: the query filter has actions; header filters present | F-18 |
| Dependency vulnerabilities | A weekly scheduled CI job running pip-audit and Trivy; fails on a runtime finding | F-19 |
| API-key scope | The key gets 403 on `/v1/events`, `/v1/overview` and another uploader's file | F-20 |
| Money precision | `1.234` (USD) refused; `12.345` (KWD) kept exactly; `XYZ` refused | F-21 |
| The error contract | 404, 422 and 500 return problem+json; a sign-in 422 never echoes the password | F-22 |
| Code changes and the fingerprint | A rule change changes the fingerprint | F-23 |
| A tampered original | The worker refuses it; the download refuses it; re-upload repairs it | F-24 |
| Migration downgrades | Downgrading 0008 with corrections present raises | F-25 |
| The restore drill | It never selects `.partial`; it runs fsck on the restore; a corrupt archive fails | F-26 |
| Automatic accepts and the discrepancy engine | An accepted fixture with an open critical discrepancy goes to review | F-28 |
| Supplier memory at scale | Memory per job independent of history size (seeded database) | F-29 |
| CI merge discipline | A deliberately failing test turns CI red (shown once for S2; keep the proof procedure in the roadmap) | F-30 |
| Real PDFs on the automatic-accept path | Any benchmark entry that is a real PDF with labels | F-05 |

## Tests that assume the developer machine

- **Unit-level "accept" tests skip the real cross-check.** An autouse fixture in `tests/unit/conftest.py` replaces the text-layer cross-check's OCR with "reads as written". Only `tests/integration/test_text_layer_trust_ocr.py` exercises the real check, so changes to `pdf/trust.py` (R-03) need integration tests too.
- **Rendering-dependent tests rely on ADR-0071.** Since that ADR, every platform renders with PDFium's built-in fonts. A pypdfium2 upgrade may change the pinned render hashes in `test_rendering_platform.py`; retake them in the production image.
- **Race tests use a 3-second window.** The blob lifecycle race tests stage competitors with a 3 s wait. On a much slower runner, the unprotected path might not finish in time. That would hide a reproduction, but it can never make a fix fail.
