# Design: checking DocuMind on public real-world data (bench-real), the Phase 5 baseline

**Status:** built (2026-10-29, ADR-0045). Test frozen, to run once per system at Phase 5's end.
Dev as is: 0 of 150 accepted, 0 accepted wrong, micro F1 0.711 (`eval/baselines/bench-real-dev.md`).

## Why

Every number so far comes from documents we generated, and the rules know our generators: the
held-out layouts scored F1 0.70 against 0.95 for familiar ones (ADR-0044). Before Phase 5 we need
two things:
1. an honest first look at how the CPU system does on documents made by **someone else**;
2. a **frozen test that Phase 5 reuses**, so every model trained on the RTX 4060 is compared with
   today's rules on exactly the same documents (your plan: "then we will compare it to rtx 4060").

## The two datasets (both approved in ADR-0021, CC BY 4.0)

| | CORD v2 | FATURA |
|---|---|---|
| What | **Real** receipts (Indonesia), photographed or scanned | Invoices rendered from 50 **real-looking templates made by others** (synthetic, but not ours) |
| Size | train 800 / validation 100 / test 100 | 10,000 images, 200 per template |
| Labels | Item rows (name, count, price), subtotal, tax, total, cash, change. **No date, no receipt number** | 24 box classes with their text (date, number, totals, seller, buyer, table...). Exact names read from its schema at download |
| What it tests | Real photos, real noise, Indonesian formats ("60.000" = sixty thousand: no cents) | Layouts and label wording we never wrote |
| Source | huggingface.co/datasets/naver-clova-ix/cord-v2, commit `7f0115a4` | zenodo.org/records/10371464 (FATURA2.zip, md5 `4c9404…`) |

## Splits, made for Phase 5

| | CORD | FATURA (split **by template**, so test layouts are unseen) |
|---|---|---|
| **train**, reserved for Phase 5 training; never evaluated on | train (800) | 30 templates |
| **dev**: looked at now, may guide fixes | validation (100) | 10 templates × 5 images = 50 |
| **test**: frozen now, run once per system | test (100) | 10 other templates × 10 images = 100 |

Seeded and deterministic, and the template lists are recorded. A test checks that no template, and
no CORD receipt, appears in two splits.

## What gets built

1. **`eval/datasets/cord-v2/dataset.yaml`** and **`eval/datasets/fatura/dataset.yaml`** (ADR-0021):
   source, licence text, the date the terms were checked, archive checksums, allowed uses. The data
   itself goes in `var/datasets/`, never committed. Attribution goes in the docs (CC BY requires
   it).
2. **`scripts/make_bench_real.py`:**
   - converts the labels into our gold format, with documented rules: CORD amounts are Indonesian
     rupiah with no cents, so "60.000" and "60,000" both mean 60000, and an ambiguous value is
     left out rather than guessed;
   - FATURA box texts lose their label words ("Total: 1,234.00" gives 1234.00);
   - writes the manifests and freezes the test split in `FROZEN`.
   I check 20 converted labels against their images by eye before freezing.
3. **The harness learns "labelled fields only".** CORD has no date or receipt number, so DocuMind's
   date for a CORD receipt cannot be scored, neither right nor wrong. Today an unlabelled field
   would count as a wrong extra value. The gold lists which fields it labels, and only those are
   scored.
4. **What is measured**, per dataset:
   - per-field accuracy on the labelled fields, and line items;
   - the safety number: accepted with a wrong labelled field;
   - wrong values the confidence model scored ≥ 0.925, and its calibration (ECE, AUROC). It was
     trained on synthetic documents only, so this shows whether it can be trusted on real ones.
   **Expect a low acceptance rate:** CORD has no receipt number or date, both required, so almost
   every CORD receipt will go to review. That is correct behaviour, not a failure. The accuracy
   and safety numbers are what count.

## The procedure

1. Download only what this check needs, after your OK: CORD validation + test (476 MB) and
   FATURA2.zip (691 MB). The CORD train split (1.8 GB) waits for Phase 5.
2. Build, spot-check, freeze.
3. **Run dev as is**: the honest first look, reported as it comes (about 15 minutes per dataset on
   CPU).
4. Then you decide on fixes. Any fix is tuned on dev only: for example, the Indonesian thousands
   separator as a configured locale setting (like the date order), or label words.
5. **The test split:** see decision 2.

## Decisions for you

1. Go ahead with the downloads: CORD v2 validation and test (2 parquet files, 476 MB in all,
   huggingface.co) and FATURA2.zip (691 MB, zenodo.org). Both CC BY 4.0, into `var/datasets/`.
2. **When the test split runs:**
   - **at Phase 5's end, once per system, side by side** (recommended): today's rules, then each
     RTX 4060 model, on the same day and with the same harness, so the comparison is exact.
     Until then, only dev is looked at;
   - or now, once, for the CPU rules, with the Phase 5 models measured against that number
     later.
3. A new dev-only extra dependency: `pyarrow` (Apache-2.0), to read CORD's parquet files.
