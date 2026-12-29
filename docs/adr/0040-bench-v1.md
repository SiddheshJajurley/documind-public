# ADR-0040: bench-v1, the benchmark for Phase 6

- **Status:** Accepted (your decision, 2026-10-28: "build bench-v1 as designed (composition as
  proposed, held-out layouts in test only, test run at the end of Phase 6), then run dev once as
  the baseline")
- **Date:** 2026-10-28

## Context

bench-v0's test split was spent on 2026-10-27 (ADR-0037), and bench-v0 covers only one-page
invoices, scans and receipt photos. Since then DocuMind reads every page, splits files, and has
credit and delivery notes. Design: [docs/BENCH_V1_DESIGN.md](../BENCH_V1_DESIGN.md).

## Decision

1. **bench-v1**: dev 190 files (213 documents), test 210 files (seeds 40000+ and 80000+): invoices
   (text, scans, unseen layout), receipt photos, credit and delivery notes (text, scans), long
   invoices, batches, look-alikes, hostile text layers. **Test also has 20 held-out layouts**
   (`synth.heldout`: invoice, credit memo, dispatch note), never run through the pipeline before
   the final run.
2. **Frozen** before anything was run: the test manifest's sha256 is in `eval/manifests/FROZEN`.
   Building twice gives byte-identical files (PDFium's random file ID and timestamp in merged PDFs
   are now pinned).
3. **Gold format v1**: the documents in each file, with pages, type, fields and items
   (`eval/LABELING_GUIDE.md`). bench-v0 gold files still read as one document.
4. **Harness**: `process_all` per file, results matched to gold documents by page range; the new
   fields (comparators fields-v1); routing table; per group, type and layout tables. **Accepted
   wrong** now also counts a wrong type, a wrong split and a wrong delivered quantity.
5. The test split runs **once, at the end of Phase 6**.

## Consequences

**Dev baseline** (2026-10-28, `eval/baselines/bench-v1-dev`, LLM off, DMY, 821 s):
- 105 of 213 documents accepted, **0 accepted wrong** (95% upper bound 2.9%); 0 line items
  verified but wrong; 190/190 files split exactly; 213/213 routed to the right type; no
  look-alike accepted.
- Micro F1 0.949 [0.932, 0.966]. Text documents are near perfect (1.000 for invoices, credit and
  delivery notes, long invoices, batches); the weak spots are where they were known to be:
  unseen-layout invoices without the LLM (0.400, as in E06), delivery-note scans (0.780: OCR
  misreads of addresses and quantities, all reviewed), invoice scans (0.921).
- **Calibration does not carry over to the new mix**: ECE 0.020, AUROC 0.834; at 0.925, 1.9% of
  the fields kept are wrong (target 0.5%, met on bench-v0 dev). None was accepted (other rules
  sent those documents to review), but the confidence threshold alone is not the safety net it was.
  The calibrator was built on invoices and receipts only; rebuilding it on a mix like bench-v1 dev
  is a candidate next step. **Done: ADR-0041 (E32)**, 0.21% at 0.925 without the tampered files.
- A metric bug was found and fixed before the official run: documents whose gold lists no items
  counted as "items verified but wrong" (70 false alarms).
