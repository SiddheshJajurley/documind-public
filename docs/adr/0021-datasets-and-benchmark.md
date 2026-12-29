# ADR-0021: Dataset policy and the bench-v0 composition

- **Status:** Accepted on 2026-10-21 (decisions M-8 and M-9 approved)
- **Date:** 2026-10-21

## Context

We need data for the OCR metrics, field extraction, line items and, later, fine-tuning. Public
document datasets often have unclear, research-only or non-commercial terms. Several derive from
the UCSF tobacco-litigation archives, and one (RVL-CDIP) has documented label noise and personal
data [DS-11]. Invoice-specific public data with a clear license is scarce.

## Dataset assessment

| Dataset | License / terms [V] | Use in DocuMind |
|---|---|---|
| **CORD v2** (receipts) | CC BY 4.0 [DS-1] | **Yes**: benchmark (dev and test) and Phase 5 training (train split) |
| **FATURA** (synthetic invoices, 50 templates) | CC BY 4.0 [DS-15] | **Yes**: benchmark and training, split by template |
| **Our synthetic generator** | Ours | **Yes**: exact labels, controlled degradations |
| **Your real documents** | Yours | **Yes, private** (M-9, approved): 20–40 documents, stored under `var/`, never committed or published |
| katanaml invoices (synthetic, no boxes) | MIT on HF; CC BY 4.0 upstream [DS-16] | Optional, for schema-level tests only |
| DocLayNet; PubTables-1M; FinTabNet.c | CDLA-Permissive [DS-7, DS-10, DS-9] | Optional, for layout and table experiments |
| SROIE | **Unclear**: not stated on the official page [DS-2] | Local evaluation only (M-8, approved). Never redistributed; never used to train a published model. |
| DocILE | **No license text; research access by request** [DS-5] | Local evaluation only (M-8, approved), once you have requested access and accepted its terms yourself. Never redistributed; never used to train a published model. |
| FUNSD | **Non-commercial, research and educational only** [DS-3] | Excluded from anything published |
| XFUND; Inv3D | **CC BY-NC-SA 4.0** [DS-6, DS-18] | Excluded from anything published |
| RVL-CDIP | No license; tobacco-archive origin; label noise and personal data [DS-11] | Excluded |
| WildReceipt; Kleister; mychen76; DocVQA | Not stated or unverified [DS-4, DS-12, DS-17, DS-14] | Excluded unless their terms are clarified |

## Decision

- **bench-v0** = synthetic (~60) + FATURA (~40) + CORD v2 (~50) + private real (20–40), as in
  proposal I.3.
- **Allowed uses per source:**

  | Source | Allowed uses |
  |---|---|
  | CORD v2, FATURA, our synthetic data | `eval-local`, `eval-publish`, `train-publish` |
  | SROIE, DocILE, your real documents | `eval-local` only |
- **Every dataset gets an `eval/datasets/<name>/dataset.yaml`** recording: source URL, license
  (exact text), the date the terms were checked, archive sha256, allowed uses (`eval-local`,
  `eval-publish`, `train-publish`), and the conversion script.
- **The harness refuses** to include a dataset in a suite whose purpose its `allowed uses` do not
  cover.
- **Labels:** Label Studio Community (Apache-2.0) for boxes and transcriptions [INF-20]; the review
  UI (ADR-0015) later for the private set.

## Rationale

The policy makes license constraints executable instead of remembered. The composition mixes exact
synthetic labels (good for localization and ablations) with real images (good for realism), within
clear terms.

## Consequences

- Published numbers will come from synthetic, FATURA and CORD data only. Real-document results
  stay private, so the portfolio must say so.
- CORD is Indonesian receipts. Its formats differ from European or US invoices, which is useful for
  separator handling and a caveat for representativeness (R11).
- **Access steps only you can take** (neither has been done):
  - DocILE needs Rossum's access-request form, and acceptance of its research terms, in your name.
  - SROIE's download needs registration on the RRC site.

  Both are optional; bench-v0 works without them.

## Verified facts relied on

DS-1 to DS-18, INF-20.

## Reconsider when

- A permissively licensed real-invoice dataset appears.
- Or you obtain written permission to use invoices from a business.

## Validating experiment

- The split-integrity test: no template, supplier or source document spans dev and test.
- Perceptual-hash duplicate detection across all sources.
