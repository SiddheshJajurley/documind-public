# Design: fixes 5–6, honest confidence on real documents

**Status:** built (ADR-0062, 2026-11-10); designed 2026-11-06. Part C fixes 5 and 6 of
[ACCURATE_LIGHT_DESIGN.md](ACCURATE_LIGHT_DESIGN.md). They follow Part A (ADR-0052), Part B
(ADR-0061) and the readability work (ADR-0058, ADR-0059).

## Today

Every extracted value gets a **calibrated confidence**: a logistic regression over reading facts,
in `calibration/model.py`. Its features are:
- OCR agreement;
- how a word was read;
- which rules confirmed it;
- the field;
- the document type;
- page facts.

A field below **0.925** goes to review (`low_field_confidence`). The model was fitted in
`scripts/build_calibration.py` on **synthetic data only**: the E15 scans, the E25 photos, and
bench-v0 and bench-v1 dev, 2,483 fields. The 0.925 threshold was chosen so that at most 0.5%
of kept fields are wrong (ADR-0037).

## Measured on real documents (cached OCR, today's model)

| Domain | Fields with a value | Right | AUROC | ECE | Kept at 0.925 | **Wrong among kept** |
|---|---|---|---|---|---|---|
| CORD receipts (bench-real dev) | 144 | 75% | 0.75 | 0.15 | 70 | **6 (8.6%)** |
| FATURA invoices (bench-real dev) | 312 | 95% | 0.69 | 0.04 | 223 | **8 (3.6%)**, all supplier names |
| Phone receipts (bench-wild dev) | 250 | 57% | 0.78 | 0.22 | 101 | **18 (17.8%)** |

The target is 0.5%. On real documents the confidence is **too high**: 7 to 36 times more errors
pass the 0.925 line than it promises. Nothing wrong is accepted today only because other gates
(retakes, required fields, review reasons) stop these documents. The confidence must be honest
on its own before DocuMind can accept real documents.

Three causes, from the earlier work:
1. **A weak agreement feature.** It counts a view that missed a word as disagreeing
   (ADR-0059); seen agreement separates right from wrong better (AUROC 0.70 against 0.63 per
   number).
2. **Synthetic training data only.** Real paper (thermal receipts, phone photos, unseen invoice
   layouts) fails in ways synthetic pages do not.
3. **One threshold for all domains.** A wrong supplier name on an invoice and a misread total on
   a phone receipt are different risks, with different error rates.

## Proposed

### Fix 5: better reading features (`calibration/model.py`, `ocr` → `extraction`)

Each field's value evidence carries two more reading facts. They are kept inside the evidence
record but not written to the output JSON, so no schema change:
- **seen agreement**: agreement among the OCR views that read the word (ADR-0059);
- **engine agreement**: whether RapidOCR's reading equals the chosen text, or it saw nothing
  there. The two OCR engines fail differently, so their agreement is evidence.

New features: the lowest and mean seen agreement over the value's words, and "RapidOCR
disagrees" or "RapidOCR missed it". The features are learned with the rest; no weight is typed.

### Fix 6: learn from real documents, judge each domain by its own data

1. **Real training data**, from the train splits only (dev and test stay unseen):
   - **300 CORD train receipts**, gold from CORD's labels, as for bench-real (`cord_gold`);
   - **120 FATURA train invoices**: 4 of each of the 30 train templates, gold from FATURA's
     annotations (`make_bench_real`'s FATURA gold).

   Each goes through the full pipeline once (about 4 hours of OCR, logged, with the laptop kept
   awake), cached in `var/calibration/`. They are added to today's synthetic rows.
2. **The domain is a feature:** receipt or invoice, crossed with how it was read (text layer,
   scan, photo).
3. **One threshold per domain**, chosen by grouped cross-validation (all of one document in one
   fold): the lowest confidence at which kept fields are at most **0.5% wrong**, as today.
   - **Proof required:** a domain gets an accept threshold only if its data prove the 0.5%:
     the 95% upper bound on wrong among kept (rule of three when none is wrong) must be at or
     under 0.5%. That needs at least about 600 kept fields with no error.
   - **Without proof, a domain stays review:** its fields keep `low_field_confidence` whatever
     their score.
   - Thresholds go into `field_confidence.json`, written by `build_calibration.py` and never
     typed.

## How it is checked

- **Grouped cross-validation on the training rows:** ECE, AUROC and wrong-among-kept per domain,
  before and after.
- **Held-out real data, never trained on:**
  - bench-real dev (CORD, FATURA) and bench-wild dev (phone receipts, evaluation only);
  - wrong among kept per domain against the 0.5% target;
  - **0 accepted wrong** in every benchmark.
- **Synthetic sets** (bench-v1 dev, the 150-document snapshot): accepted documents must stay
  correct. If the text-layer domain loses accepts, I report it.
- **A new risk to watch:** if a real domain earns a threshold, DocuMind may start **accepting
  real receipts or invoices**. Any such accept is listed one by one and checked against the gold
  before I commit.

## Decisions for you

1. **Training data:** OCR 300 CORD train receipts and 120 FATURA train invoices (about 4 hours,
   train splits only), recommended; or keep fitting on synthetic data only.
2. **Per-domain proof:** a domain may accept fields only when its own data prove at most 0.5%
   wrong at 95% confidence, otherwise review (recommended); or one shared threshold as today.
