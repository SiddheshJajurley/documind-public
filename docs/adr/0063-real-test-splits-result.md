# ADR-0063: The bench-real and bench-wild test splits, run once: the real-document result

- **Status:** Accepted (your request, 2026-11-10: "continue building and testing it and make it
  to production stage"; the plan to run the frozen real splits once, after fixes 5–6)
- **Date:** 2026-11-10

## What was run

- **When:** 2026-11-10, logged in `var/eval-runs.log` as `--final bench-real-test.jsonl` and
  `--final bench-wild-test.jsonl`. They are the only runs of these splits; both are now
  **spent**.
- **The inputs:** both manifests matched `eval/manifests/FROZEN` (bench-real `939cfec1…`,
  bench-wild `8591143…`), and every file matched its sha256.
- **The code:** commit `e2abfb0` (ADR-0062), the code now in production. Settings as on dev:
  OCR tesseract+rapid-w2, LLM and tagger off, today fixed at 2026-12-31, field confidence
  0.925 raised to the per-domain bars. Dates: DMY for bench-real, MDY for bench-wild. Nothing was
  changed after seeing the results.
- **Logs:** `var/logs/2026-11-10_bench-real-test-final.log` and
  `var/logs/2026-11-10_bench-wild-test-final.log`; no OCR failure in either.
- **WildReceipt** is for local evaluation only: only scores are reported here; its images,
  values and per-document outputs stay in `var/`.

## Results, as they came

| | bench-real dev | **bench-real test** | bench-wild dev | **bench-wild test** |
|---|---|---|---|---|
| Documents | 150 | **200** (100 CORD, 100 FATURA) | 100 | **100** |
| Accepted | 0 | **0** | 0 | **0** |
| **Accepted with a wrong field** | 0 | **0** | 0 | **0** |
| Human review / retake photo | 83 / 67 | **128 / 72** | 37 / 60 | **33 / 67** |
| Micro F1 | 0.827 | **0.870** [0.835, 0.899] | 0.569 | **0.581** [0.517, 0.634] |
| Wrong-value rate | 0.112 | **0.071** | 0.358 | **0.329** |
| Confidence ECE | 0.033 | **0.026** | 0.083 | **0.085** |
| Confidence AUROC | 0.909 | **0.955** | 0.865 | **0.843** |
| Wrong among fields kept at 0.925 | 2.8% | **0.6%** (3 of 507) | 7.0% | **8.0%** |

**bench-real test, by source:**
- **FATURA invoices** (100, held-out templates): micro F1 **0.976**. Date, due date and currency
  are all right, and the document number is 0.98. Routed right: 80; 20 went to "unknown".
- **CORD receipts** (100, phone photos): micro F1 **0.529**; 68 asked for a retake.

**Line items verified but wrong:** 2 on bench-real (`cord-test-063`, `cord-test-081`, each
missing a 0.00 row from the gold) and 1 on bench-wild. All three were in review, not accepted.

## What this shows

- **Safety holds on unseen real documents:** 300 real documents, 0 accepted, so 0 accepted
  wrong. The 95% bound on a wrong acceptance cannot be stated, because nothing was accepted.
- **The confidence is honest where it has a bar.** On real invoices and receipts it separates
  right from wrong well (AUROC 0.955). Among the fields it keeps, 0.6% are wrong against the
  0.5% target, with 3 errors. Phone receipts are still at 8%, which is why ADR-0062 gives
  receipts no bar: every receipt field is reviewed.
- **Why nothing is accepted:**
  - **FATURA invoices are read almost perfectly, yet are never accepted.** An OCR'd document
    number is always reviewed (`ocr_document_number_unchecked`, ADR-0026), and every FATURA
    page is an image. *Corrected 2026-11-10:* that rule is **not** the only blocker. On the
    FATURA train pages, the arithmetic and date rules fail and the supplier name falls below
    its bar too; only 3 of 193 OCR'd invoice pages had the number as their only reason
    ([OCR_IDENTIFIERS_DESIGN.md](../OCR_IDENTIFIERS_DESIGN.md)).
  - **Receipts:** 68 of 100 CORD photos and 67 of 100 phone receipts asked for a retake
    (`document_cut_off`, `unread_marks`, `numbers_unreadable`). The rest had no proven
    confidence bar.
- **Dev predicted test well:** every test figure is within or above its dev interval. No
  overfitting to dev shows.

## Production at this point

- `documind/app:0.1.0` is built from commit `e2abfb0`, with `apt` at the CVE-2026-109518 fix
  (`5bb1947`).
- `scripts/security_check.py`: 0 failures, 0 HIGH findings.
- `scripts/verify_prod.py`: 17 of 17 checks pass over HTTPS.
- **Before the upgrade:** a backup (`daily-20261110T141540Z`); the previous image is kept as
  `documind/app:rollback-20261110`.

## Reconsider when (what would let real documents be accepted)

1. **A check of OCR'd document numbers and supplier names** (ADR-0026's option C), proven on new
   invoice data, since this test split is spent. Design:
   [OCR_IDENTIFIERS_DESIGN.md](../OCR_IDENTIFIERS_DESIGN.md).
2. **More real receipts** for the calibration, so `receipt_ocr` can prove a bar (it was at 0.95%
   against 0.5%).
3. **Retakes on receipts:** half of the real receipt photos ask for a retake. The retake measures
   should be checked against what a person would actually re-shoot.
4. **The ADR-0062 follow-up:** words recovered only by the second engine should say
   `engine = "missed"`.

## Validating experiment

New real documents (not these spent splits): any accepted document with a wrong field shows the
gates do not hold.
