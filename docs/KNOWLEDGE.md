# DocuMind knowledge base: the architecture, what we did and why, and what to learn

*Written 2026-11-10, at production stage; updated 2026-11-11 (ADR-0001 to ADR-0066).*

This is the learning map of the project. It has two levels:
- **Part A, the high level:** what the system is, how it is put together, the principles behind
  every choice, and the story of how it got here, with the measurement that justified each step.
- **Part B, the low level:** each mechanism in turn: what it does, where the code is, why it is
  built that way, and **the idea worth learning** from it.
- **Part C** is a study plan in order, and **Part D** a glossary.

For a walk through one document, step by step, read [SYSTEM_GUIDE.md](SYSTEM_GUIDE.md). For any
decision in depth, read its ADR in [adr/](adr/README.md): each one lists the alternatives and why
they lost.

---

# Part A: the high level

## A1. The problem and the promise

DocuMind reads invoices, receipts, credit notes and delivery notes: text PDFs, scanned PDFs and
phone photos. It returns the values a bookkeeper needs (supplier, number, dates, currency,
subtotal, tax, total, amount paid, line items). For each value it also returns where on the page
it was found, and how sure it is.

**The promise is not "always right". It is "never silently wrong".** Every document gets one of
three decisions:

| Decision | Meaning |
|---|---|
| `accept` | Every value is proven right enough to skip a person |
| `human_review` | A person checks it; the reasons say exactly which fields and why |
| `retake_photo` | The photo cannot be read well enough; take it again |

The number that matters most is **accepted with a wrong field**. It must stay 0 on every
benchmark, and it has: 0 on every run to date, including 300 unseen real documents
(ADR-0063). Accuracy (F1) matters, but a wrong value that nobody checks is worse than a right
value that a person confirms.

**Why this framing:** in accounting, a silent error (a wrong total paid, a duplicate invoice)
costs far more than a minute of review. So the system is built to *know what it does not know*.
Much of the work below is about making "how sure" honest.

## A2. The architecture

```
 browser / curl / CLI
        │ HTTPS (Caddy, TLS, the only open port, 127.0.0.1:8443)
        ▼
 ┌──────────────┐   row + file   ┌─────────────────┐   job (PostgreSQL queue)   ┌──────────────┐
 │  API         │ ─────────────► │  PostgreSQL 18  │ ◄────────────────────────► │  worker      │
 │  FastAPI     │                │  documents,     │                            │  pipeline    │
 │  accounts,   │ ◄───────────── │  extractions,   │                            │  (same code  │
 │  review page │   results      │  review events  │                            │  as the CLI) │
 └──────────────┘                └─────────────────┘                            └──────┬───────┘
        │                         blobs: files by sha256 (content-addressed)          │
        │                                                                              ▼
        │                                         OCR: Tesseract 5.5 + RapidOCR (ONNX), CPU
        │                                         optional: a small local LLM (llama.cpp)
        ▼
 the review page: the page image, a box on every value, the reasons, edit / approve
```

- **A modular monolith** (ADR-0001): one Python package, two processes (API and worker) and one
  image. There are no microservices: one person runs this on one laptop.
- **PostgreSQL is also the job queue** (ADR-0010, Procrastinate). There is one less service to run,
  and experiment E12 killed workers mid-job to prove that jobs survive.
- **One pipeline, three entry points:** the CLI (`python -m documind process`), the worker and
  the evaluation harness all call `pipeline/process.py`. **A number measured in an experiment
  is therefore the number you get in production.** This is the most important structural choice.
- **Two Docker Compose stacks:** development (`-p documind`) and production (`-p documind-prod`,
  `compose.prod.yaml`). Production adds HTTPS through Caddy, accounts, nightly backups, a
  read-only filesystem and security checks (ADR-0042, ADR-0043).
- **CPU only** (ADR-0022). Training a model is the only thing that may need the GPU laptop. The
  product must run on any machine.

### The pipeline inside the worker

```
 file ─► check & sniff ─► sandbox parse ─► choose the path ─┬─ text PDF: text layer, cross-checked by OCR
                                                           ├─ scanned PDF: render 300 DPI ─┐
                                                           └─ photo: find paper, flatten ──┤
                                                                                           ▼
                                        several image views ─► Tesseract per view + RapidOCR ─► vote
                                                                                           │
   readability verdict (retake?) ◄─────────────────────────────────────────────────────────┤
                                                                                           ▼
   words ─► lines ─► document type ─► labels ─► candidates ─► resolver ─► fields ─► normalise
                                                                                           │
   validation rules (arithmetic, dates, required) ◄────────────────────────────────────────┘
        │
        ▼
   per-field review reasons ─► calibrated confidence ─► per-domain bar ─► identifier check
        │                                                                   ─► supplier memory
        ▼
   decision: accept / human_review / retake_photo, with reasons ─► JSON (versioned schema)
```

## A3. The principles (each one learned the hard way)

1. **Never invent a value.** If it is not on the page, it is `missing`; if two readings fight,
   it is a `conflict`. Models may *propose*, but a value must be found in the page's words
   (ADR-0052).
2. **Check with arithmetic, never "fix" with it.** Items add up to the subtotal, and subtotal plus
   tax equals the total. The arithmetic may choose between readings that are *on the page*, but it
   never makes a number up. Sums are exact: a 1-cent tolerance once let a misread digit pass (E21).
3. **Learned, not hard-coded.** Thresholds, label phrases, routing widths and confidence bars are
   all fitted on data and stored in `src/documind/lexicon/*.json` or the calibration file, with
   the script that made them. A number typed into the code is a guess; a number learned from
   data comes with its evidence.
4. **Every claim is measured.** Each rule came from an experiment (`experiments/E12–E32`) or
   a benchmark run, and the ADR records the measured before and after.
5. **Honest evaluation:** test splits are frozen (sha256 in `eval/manifests/FROZEN`), refused
   without `--final`, logged, and **run once**. Tuning happens on dev only. Once a test split is
   used, it is spent.
6. **Prove, don't hope.** "At most 0.5% of accepted fields wrong" is shown with a 95% upper
   bound (Clopper–Pearson). It is not enough that the observed error rate looks small.
7. **Local first, private by default.** No cloud APIs. The LLM is local, and logs never carry
   document content (ADR-0036). WildReceipt data is used for local evaluation only.
8. **Review is part of the product,** not a failure. A person's confirmation is the strongest
   evidence there is, and ADR-0064 now reuses it (supplier memory).

## A4. The story: what was built, in order, and why

| Phase | What | Why | Key measurement |
|---|---|---|---|
| **0. Plan** (ADR-0001–0022) | Stack, licences, datasets, a separate repository | Decide the hard-to-change things first | — |
| **1. Read** (Stage 1, ADR-0023–0027) | Safe decoding; photo flattening; multi-view OCR with a vote; field extraction; the first rules | A single OCR pass is wrong in ways it does not notice. Several views that agree are a free "how sure" signal | Recovery raised number accuracy 0.818 → 0.943; consensus beat one pass on every damage type |
| **1.6 Service** | FastAPI, PostgreSQL, worker, review page | Use it like a product, not a script | E12: a killed worker loses no job |
| **2. Trust** (ADR-0028–0030) | A second OCR engine as a voter; the text-layer cross-check; the parser sandbox | Tesseract's views share blind spots; PDFs can lie (hidden or tampered text); files can be hostile | Tampered PDFs accepted wrong 40/80 → 0/80 |
| **3. Understand** (ADR-0031–0033) | Document types, versioned schemas, a linker, a small local LLM that fills gaps | Credit notes and delivery notes differ from invoices; some layouts defeat the rules | Unseen layouts 40 → 160 of 160 fields with the LLM, never self-confirming |
| **4. Operate** (ADR-0034–0037) | Review editing with an audit trail; deletion; metrics; **calibrated confidence**; the first frozen test | A product needs review, retention and observability. "How sure" must be a real probability | bench-v0 test: 0/20 accepted wrong; ECE 0.005 |
| **6. More types, deployment** (ADR-0038–0044) | Multi-page and multi-document files; credit and delivery notes; bench-v1; HTTPS, accounts, security scans | Real inboxes hold mixed files; it must run safely on this laptop | bench-v1 test: 0/99 accepted wrong |
| **Real data** (ADR-0045–0051) | bench-real (CORD and FATURA); learned labels, supplier finder and name correction | Synthetic data only takes you so far; real paper is different | bench-real dev F1 0.71 → 0.82 |
| **Accurate and light** (ADR-0052–0061) | One proposer contract; phone-photo fixes; bench-wild; readability learned from real photos; ONNX tagger | The user chose: accurate, light, CPU, with one plug-in contract for models | bench-wild F1 0.48 → 0.57; retakes 83 → 62 |
| **Honest confidence** (ADR-0062) | Real training data, seen-agreement and second-engine features, a **proven bar per domain** | On real documents the confidence promised 0.5% errors but delivered 3–18% | bench-real dev AUROC 0.74 → 0.91 |
| **Final tests and production** (ADR-0063) | The real test splits run once; production upgraded; security fix | Close the loop honestly | 0/300 accepted wrong; FATURA F1 0.976 |
| **Identifier check, rules, receipts** (ADR-0064–0066) | Two-reader number check; supplier memory; FATURA's rule failures explained; receipts tested against all of CORD | OCR'd numbers and supplier names block nearly every scanned invoice | 623 passing numbers, 0 wrong (bound 0.48%); bench-v1 dev 105 → 109 accepted, 0 wrong |
| **Reliability remediation** (ADR-0068–0070) | A per-content database lock for files and rows; an extraction fingerprint that names the models and learned files; authentication settings that fail closed | An external code audit found races, cache reuse across models, and a typo that turned sign-in off | 5 races, the fingerprint gaps and the auth typo each reproduced on `main`, then fixed with tests |
| **Audit fixes** (PRs #7–#12, ADR-0072) | A reviewed result is never overwritten; PDF text is compared as values; page problems only make a decision stricter; security fixes | A full audit found ways a wrong amount could be accepted or an approved record changed | Each fixed with a test that failed first |
| **Public invoices** (ADR-0073, 0074) | Numbers with underscores; "Total Price" headings; German and French labels | Testing on downloaded public samples found one accepted with a cut number | German and French always go to review |
| **Safer, lighter, easier** (ADR-0075–0077) | Code changes re-read a file; accepts pass the approval checks; smaller image; `start`, `doctor`, `import` | Everyday use | Image 1.85 → 1.11 GB (1.2 GB after the security updates) |
| **Suppliers and the LLM** (ADR-0078, 0079) | The supplier is not the logo or buyer; LLM amounts that do not add up are withdrawn | Position memory, "LLM on text only" and early OCR stop were measured first and rejected | Wrong LLM values on 83 documents: 27 → 7 |

Phase 5 (fine-tuning a model on the GPU laptop) was deliberately moved to the end. The kit is
built (ADR-0047, ADR-0061), but the user chose CPU fixes first.

## A5. The gates a document passes before `accept`

Every gate can only send a document to review or retake. None can force an accept.

1. **The file is safe and parseable** (sandbox, size guards). Otherwise: `rejected`.
2. **The photo is readable** (resolution, cut-off, unreadable numbers). Otherwise: retake, or
   review when the arithmetic proves the figures are there (ADR-0056, ADR-0058).
3. **The type is known** (invoice, receipt, credit note, delivery note). `unknown` goes to review.
4. **The required fields are present** (total, date, document number; ADR-0027).
5. **The rules pass:** the arithmetic, the dates, the tax rate; and, when required, line items
   that add up (ADR-0025).
6. **Every value is read with agreement:** no `uncertain_ocr` unless the arithmetic vouches for it.
7. **Every value is above its domain's proven confidence bar** (ADR-0062). Domains without a
   proven bar (receipts, unknown types) always go to review.
8. **Identifiers:** an OCR'd number passes only the proven two-reader check (ADR-0064). Otherwise
   it goes to review, as under ADR-0026.
9. **Text layers are cross-checked against OCR** (ADR-0029).

## A6. Where it stands, honestly (2026-11-11)

| Benchmark | Documents | Accepted | Accepted wrong | Micro F1 |
|---|---|---|---|---|
| bench-v1 dev (synthetic, all types) | 213 | 109 | 0 | 0.952 |
| bench-real **test** (CORD + FATURA) | 200 | 0 | 0 | 0.870 |
| bench-wild **test** (phone receipts) | 100 | 0 | 0 | 0.581 |

- **Text PDFs** are accepted when everything checks out.
- **Scanned invoices** from a known supplier, whose number both engines read identically, are
  now accepted (ADR-0064). Each supplier's first document is always reviewed.
- **Real documents** in the benchmarks are read well but still not accepted: FATURA's own
  numbers never add up (ADR-0065: the data, not the rules), and receipts have no proven
  confidence bar. All 799 CORD train receipts were not enough to prove one (ADR-0066); it needs
  about 2,000 labelled receipts (from approved reviews) or a better reader (Phase 5).
- **Phone receipts** are the hardest: about 6 in 10 ask for a retake. That is justified: those
  are read much worse (43% of fields right, against 68% for the ones sent to review; ADR-0066).

---

# Part B: the low level, mechanism by mechanism

Each section has four parts: **what** the mechanism does, **where** the code is, **why** it is
built this way, and **learn**, the general idea worth knowing.

## B1. Input safety

- **What:** the file type is sniffed from the bytes, not the name. Images are decoded safely,
  renders are guarded by size (≤ 40 megapixels), and parsing runs in a **sandbox child process**
  with a timeout (and a memory limit on Linux). A job that crashes workers is stopped after 3
  runs.
- **Where:** `ingestion/images.py`, `sandbox.py`, `jobs/tasks.py`; ADR-0030; corpus
  `synth/hostile_files.py`.
- **Why:** a PDF or image parser is written in C. A crafted file can hang it or exhaust its
  memory. The worker must survive any file (E27: 23 of 23 hostile files handled).
- **Learn:** *defence in depth*; process isolation; the **poison-pill** problem in job queues;
  "parse, don't trust".

## B2. Choosing the path, and trusting a text layer

- **What:** a PDF with real text uses it directly (exact, fast). A scan is rendered and read by
  OCR, and a photo goes through the photo pipeline. A text layer is **cross-checked**: the
  important values are compared with OCR of the same spot. Hidden text is dropped, and a
  mismatch goes to review.
- **Where:** `pipeline/process.py`, `pdf/text_layer.py`, `pdf/trust.py`; ADR-0029.
- **Why:** a text layer can be tampered with (white text, a different number from the visible
  one). E26: 40 of 80 tampered PDFs were accepted wrong before the check, and 0 after.
- **Learn:** *never trust a single source*; adversarial inputs; checking a cheap channel against
  an independent one.

## B3. Photos: find the paper, flatten it, measure it

- **What:** find the paper's four corners, then warp it flat with a **homography**, turn it
  upright and measure its quality (text height, contrast, cut-off at the frame).
- **Where:** `imaging/document.py`, `imaging/quality.py`, `pipeline/photo.py`,
  `domain/geometry.py`; ADR-0024.
- **Why:** OCR expects a flat, upright page. Boxes on the review page must map back to the
  original photo.
- **Learn:** projective geometry (a homography as a 3×3 matrix); OpenCV contours; why
  measuring the input decides what the output can promise.

## B4. OCR: several views, two engines, one vote

- **What:**
  - Each page is turned into several **views** (binarised, contrast-stretched, scaled...), and
    Tesseract reads each one.
  - RapidOCR (PP-OCR small, on ONNX Runtime) reads too, as a **voter with weight 2**.
  - Words are aligned across views, and the **consensus** picks each word's text.
  - **Agreement:** the weighted share of views whose reading matches the chosen text (by edit
    distance).
  - **Seen agreement:** the same, counting only the views that read the word at all; a view
    that missed it abstains.
  - **Engine:** whether RapidOCR agreed, disagreed or missed the word.
  - **Recovery** re-reads words that the views lost, and **tiling** reads tall receipts in pieces.
- **Where:** `imaging/views.py`, `ocr/multiview.py`, `ocr/consensus.py`, `ocr/recovery.py`,
  `ocr/tiling.py`, `ocr/rapid.py`, `ocr/tesseract.py`; ADR-0023, ADR-0028, ADR-0059.
- **Why:**
  - One OCR pass is wrong without knowing it. Views that agree are a free confidence signal.
  - Tesseract's views share blind spots ("7.13" read as "Hels" in all of them). A different
    engine makes *different* mistakes, so its agreement is real evidence.
  - Counting a missed word as a disagreement made good words look doubtful (ADR-0059).
- **Learn:** *ensembles* and why their members must make independent errors; edit distance
  (Levenshtein); sequence alignment; weighted voting; ONNX Runtime for CPU inference.

## B5. Readability: when to ask for a retake

- **What:** a photo gets `retake_photo` when its resolution is too low, it is cut off, or too
  many numbers are unreadable: mean **seen agreement** below **0.79**, learned on 200 CORD train
  photos. Soft retakes (cut off, numbers unreadable) yield to the arithmetic: if the total is
  confirmed, the figures are there, so the photo goes to review instead (ADR-0056, ADR-0058).
- **Where:** `ocr/readability.py`, `lexicon/readability.json`, `scripts/build_readability.py`;
  ADR-0059, ADR-0060.
- **Why the blur check was rejected:**
  - A controlled experiment blurred 40 photos and tested every sharpness measure.
  - Reading stayed 85% right, and no measure separated bad photos well enough: AUROC 0.73,
    against a 0.85 bar.
  - So no blur rule was added. **A rule that cannot be shown to work is not added.**
- **Learn:** *a classifier's threshold is a trade-off* (retakes annoy people; misses cause
  errors); AUROC; controlled experiments where you change one variable and measure.

## B6. From words to fields

- **What:**
  - **Lines:** words are grouped into lines by geometry (`tokens.py`).
  - **Document type:** points from titles and keywords. Receipts are also recognised by their
    **narrow text** (54 characters, learned; ADR-0055).
  - **Labels** ("Invoice No", "Grand Total") are found, some of them **learned from CORD
    train** (ADR-0048).
  - **Candidates:** each label proposes values to its right or below (`candidates.py`).
  - **The resolver** picks one per field, deterministically, with a recorded reason
    (`resolver.py`).
  - **Supplier:** the first name-like line above the contact lines (phone, address, tax
    number), with title words and contact keys learned from FATURA train (ADR-0051, ADR-0057).
  - **Dates:** the page's own evidence sets the day/month order when it can (a "27" can only be
    a day); otherwise the configured order is used. A label glued to its date, and the single
    date on a page, are handled (ADR-0054).
  - **Amounts:** international, European and Indian grouping, and currencies with no cents
    (rupiah) (`normalize/amounts.py`).
- **Where:** `extraction/`, `normalize/`, `lexicon/`; ADR-0007, ADR-0031.
- **Why candidates plus a resolver,** not one regular expression per field: every possible
  reading stays visible. A conflict is reported, not hidden, and the choice can be explained.
- **Learn:** *information extraction* as candidate generation plus ranking; layout-aware text
  (2-D, not 1-D); the date ambiguity problem; locale-aware number parsing.

## B7. Validation rules

- **What:** named, versioned rules:
  - `R-ARITH-001`: the items sum to the subtotal;
  - `R-ARITH-002`: subtotal + tax (± service charge or discount) = total;
  - `R-ARITH-003`: quantity × unit price = amount, for each item;
  - `R-TAX-001`, `R-TAX-002`: the tax against its printed rate;
  - `R-DATE-*`: date sanity;
  - `R-REQ-001`: the required fields;
  - `R-PAY-001`: the amount paid;
  - `R-QTY-*`: delivery note quantities;
  - `R-CRN-001`: credit notes.

  A **passing** rule *confirms* the fields it involves, and a confirmed field may have a less
  sure reading (`uncertain_ocr` is cleared). A **failing** rule is a review reason.
- **Where:** `validation/rules.py`; ADR-0033.
- **Why:** money documents carry their own proof. A receipt that adds up is strong evidence that
  every number was read right.
- **Learn:** *redundancy as error detection* (like a checksum); a rule should report, not
  repair.

## B8. Line items and re-reading

- **What:** item rows come from the column layout. When the items do not add up, the amount
  column is **re-read** from the image with several crops and binarisations. A lost decimal
  point is restored only when the arithmetic then holds (ADR-0025, E19, E20). Item names are
  trimmed at their edges on learned evidence, and corrected by a **noisy-channel** model
  (ADR-0049, ADR-0050).
- **Where:** `extraction/line_items.py`, `pipeline/reread_items.py`, `ocr/amount_reread.py`,
  `extraction/names.py`, `extraction/name_edges.py`.
- **Why:** item tables are the hardest part of photos. Re-reading only where the arithmetic
  points is cheap and safe.
- **Learn:** the *noisy channel model* (P(word) × P(misreading | word)); a confusion matrix of
  OCR errors; targeted re-processing.

## B9. Calibrated confidence and the per-domain proof (the heart of "honest")

- **What:**
  - A logistic regression turns each field's reading facts into **the probability that the
    value is right**. The facts are: agreement, seen agreement, whether the second engine
    agreed, which rules confirmed it, the field, the document type, page facts and the domain.
  - It is trained on synthetic and real train data (3,506 fields).
  - **Calibrated** means: of all fields given 0.9, about 90% are right.
  - Each **domain** (`text_layer`, `invoice_ocr`, `receipt_ocr`, `other_ocr`) gets a **bar**:
    the lowest confidence at which the fields kept have a **95% upper bound on error ≤ 0.5%**
    (Clopper–Pearson).
  - A domain with no such bar reviews every field.
- **Where:** `calibration/model.py`, `calibration/field_confidence.json`,
  `scripts/build_calibration.py`; ADR-0037, ADR-0041, ADR-0062.
- **Why:**
  - Agreement alone is not a probability.
  - On real documents, the old synthetic-trained model promised 0.5% errors and delivered 3–18%.
  - Per domain, because error rates differ tenfold between a clean text layer and a thermal
    receipt.
  - An upper bound, not the observed rate, because a domain with few fields could otherwise
    "pass" by luck.
- **Measured:** bench-real test AUROC 0.955, ECE 0.026, 0.6% wrong among kept fields.
- **Learn:**
  - logistic regression;
  - **calibration** (reliability diagrams, ECE = the expected calibration error);
  - **AUROC** (how well scores rank right above wrong);
  - **cross-validation** grouped by document, so a document's fields never sit on both sides;
  - **binomial confidence intervals** (Clopper–Pearson, and the "rule of three": with 0
    errors in n, the 95% bound is about 3/n);
  - *selective prediction* (risk against coverage).

## B10. Identifiers: the two-reader check and supplier memory (ADR-0064)

- **What:**
  - **Number check:** an OCR'd document number (or order reference, or original invoice number)
    skips review only when every view and the second engine read *exactly* the same text, and
    it is shaped like an identifier (a digit; not an amount, not a date). This applies only in a
    domain where it is **proven** (≥ 598 passing numbers with 0 wrong). Invoice OCR is:
    623 passing, 0 wrong, 95% bound 0.48%.
  - **Supplier memory:** remembers supplier names a person approved (or that came from exact
    text layers). A later OCR'd name that both readers agree on and that matches a remembered
    supplier counts as confirmed (`R-SUP-001`). The same supplier with the same number is
    flagged `possible_duplicate`. An unusual number shape, for a supplier with 5 or more
    numbers of one shape, is flagged too. Numbers are kept per document type: a supplier's
    credit notes and invoices are different series (a first run got this wrong).
- **Where:** `extraction/identifiers.py`, `suppliers.py`, `storage/db.py` (`supplier_memory`),
  `scripts/build_number_check.py`, `lexicon/identifier_check.json`.
- **Why:**
  - Of 1,085 OCR'd numbers in the proof, 15 were wrong. Twelve were caught by the second
    engine disagreeing; three were amounts both engines agreed on, caught by the shape test.
  - Replayed on 900 FATURA invoices, the memory lifted 406 names, all right, and let none of
    the 155 wrong names through.
  - Supplier name errors are *wrong lines* ("Rhonda Cruz" for "Morton-Leach"), which both
    engines read correctly. Only memory catches them.
  - Learning from confirmed documents only means a misreading can never teach itself.
- **Learn:** *independent evidence*; human-in-the-loop learning; entity resolution (normalising
  names); why duplicate detection matters in accounts payable.

## B11. Models that propose: the LLM, the tagger, ONNX

- **What:**
  - One **proposer contract** (ADR-0052): any model (the small local LLM Qwen3.5-2B, or a
    fine-tuned LiLT word tagger) may *propose* a value.
  - A proposal is kept only if it is **grounded** in the page's words and re-parsed by the
    rules' own parsers.
  - A proposal never confirms itself: only arithmetic can.
  - Modes: `fill` (gaps only) or `check` (a disagreement is a review reason).
  - The tagger runs on **ONNX Runtime** without PyTorch (ADR-0061): 278 ms per page, against
    449 ms in PyTorch. Its export is self-checked against PyTorch.
- **Where:** `proposers/`, `llm/`, `models/tagger.py`, `scripts/export_onnx.py`,
  `scripts/train_lilt.py`.
- **Why:** models generalise to unseen layouts but can hallucinate. Grounding plus rule checks
  give their reach without their risk. ONNX keeps production small: no 2 GB of PyTorch.
- **Learn:**
  - *grounding* and hallucination;
  - layout-aware transformers (LiLT, LayoutLM: text plus 2-D boxes);
  - token classification (BIO tags);
  - model export and why int8 quantisation must be measured: 12% of tags changed on the
    random head.

## B12. Evaluation: the benchmarks and the metrics

- **What:**
  - **Benchmarks:** each has dev and test splits.

    | Benchmark | What it holds |
    |---|---|
    | bench-v0, bench-v1 | Synthetic, with exact truth; v1 has every type, multi-document files, hostile files and held-out layouts |
    | bench-real | CORD receipts and FATURA invoices |
    | bench-wild | WildReceipt phone photos, local only |

  - **The harness:** `python -m documind eval run --manifest ... --out ...`.
  - **Metrics:** per-field precision, recall and F1; micro and macro F1 with **bootstrap**
    95% intervals; the wrong-value rate; decisions; **safety** (accepted with a wrong field,
    with its rule-of-three bound); calibration; routing; line items; the per-file document
    split.
- **Where:** `evaluation/`, `eval/manifests/`, `scripts/make_bench_*.py`; ADR-0014, ADR-0040,
  ADR-0045, ADR-0053.
- **Why:**
  - Synthetic data gives exact truth and unlimited volume. Real data shows what synthetic
    misses: real data dropped F1 from 0.95 to 0.71 at first.
  - Held-out layouts and templates test generalisation, not memory.
  - A frozen test split, run once, keeps the numbers honest.
- **Learn:**
  - train, dev and test discipline, and *test-set leakage*;
  - F1 and its micro and macro averages;
  - the bootstrap;
  - why you report a confidence interval;
  - *Goodhart's law*: tune on dev and the dev number stops meaning anything, so test once.

## B13. Storage, the queue, review and lifecycle

- **What:**
  - **Documents:** one row per sha256, and files stored **content-addressed** (by hash), so an
    upload is idempotent.
  - **Extractions:** one row per (document, settings, part).
  - **The queue:** Procrastinate on PostgreSQL, with heartbeats, a retrier for stalled jobs,
    and a cap of 3 runs.
  - **Review:** the reviewer's values sit *beside* the machine's (`reviewed`, never over
    `result`), under **optimistic locking** (`version`), with an **append-only audit trail** (a
    trigger refuses UPDATE and DELETE).
  - **Lifecycle:** complete deletion, optional retention, and `fsck` to check that the database
    and the blob store agree.
- **Where:** `storage/`, `jobs/tasks.py`, `review.py`, `api/app.py`; ADR-0010, ADR-0011,
  ADR-0034, ADR-0035.
- **Why:**
  - At-least-once delivery means a job may run twice, so every write is idempotent.
  - Reviewers race each other, hence the locking.
  - Auditors need history that cannot be rewritten.
  - Privacy law needs real deletion.
- **Learn:** idempotency; at-least-once delivery against exactly-once; optimistic versus
  pessimistic locking; content addressing; append-only logs; database migrations (Alembic,
  up and down).

## B14. Production and security

- **What:**
  - **HTTPS:** Caddy with an internal certificate authority, the only published port, on
    127.0.0.1.
  - **Accounts:** Argon2id passwords, a lockout after 5 failures, cookie sessions with idle and
    absolute timeouts, and an Origin check on writes.
  - **API key:** it may upload and read, but not approve.
  - **The containers:** a read-only filesystem, a non-root user, dropped capabilities, and
    images pinned by digest.
  - **Security checks:** `pip-audit` and Trivy scans, a CycloneDX **SBOM**, and a licence policy.
  - **Operations:** nightly backups with a restore drill, `verify_prod.py` (17 checks over
    HTTPS), and runbooks.
  - **Upgrades:** take a backup, build the image *from the commit* (never from a dirty working
    tree), keep a rollback tag, then verify.
- **Where:** `compose.prod.yaml`, `docker/`, `accounts.py`, `scripts/verify_prod.py`,
  `scripts/security_check.py`, `docs/THREAT_MODEL.md`, `docs/runbooks/`; ADR-0042, ADR-0043.
- **Why:** a threat model (24 threats) drove each control. The 2026-11-10 scan found a HIGH
  vulnerability in `apt` in the base image; it was pinned to the fixed version the same day.
- **Learn:** threat modelling (STRIDE); password hashing (why Argon2id, not SHA-256); CSRF and
  Origin checks; least privilege in containers; supply-chain security (pinning, SBOM, CVE
  scanning); "backups you have not restored are not backups".

## B15. Observability

- **What:** JSON logs through an **allowlist** (never document content, never exception
  messages, never query strings), and `/metrics` computed from the database. Long runs log one
  progress line per item, with the time left, to `var/logs/`.
- **Where:** `logs.py`, `api/metrics.py`; ADR-0036.
- **Learn:** structured logging; privacy by default in logs; why metrics computed from the
  source of truth beat counters that drift.

---

# Part C: what to learn, in order

Each topic comes with why it matters here, and where it shows in the project.

1. **Python packaging and tests:** `uv`, the `src` layout, pytest, fixtures, markers (`db`).
   *Everything here is tested; 600+ tests.* (`pyproject.toml`, `tests/`)
2. **Image basics:** grayscale, thresholding (Otsu), blur, resolution and DPI, homographies.
   *OCR quality starts at the pixels.* (B3, B4)
3. **OCR and how it fails:** Tesseract's page segmentation modes; deep OCR (detection plus
   recognition, PP-OCR); typical confusions (5/S, 0/O, a lost decimal point). (B4)
4. **Edit distance and alignment:** Levenshtein, normalised edit distance, aligning several
   readings. *This is how the vote works.* (B4)
5. **Ensembles and independence:** why two different engines beat five views of one. (B4, B10)
6. **Information extraction:** candidates plus resolver; layout as 2-D; parsing dates and
   amounts across locales. (B6)
7. **Probability and statistics:**
   - the binomial distribution;
   - confidence intervals: Clopper–Pearson, the rule of three, the bootstrap;
   - why "0 of 99 wrong" is still not "0% wrong".

   (B9, B12)
8. **Classification metrics:** precision, recall and F1; AUROC; the trade-off of a threshold.
   (B5, B9)
9. **Calibration:** logistic regression as a probability model; reliability diagrams; ECE;
   selective prediction. *The centre of "never silently wrong".* (B9)
10. **Evaluation discipline:** train, dev and test; leakage; held-out layouts; frozen splits;
    reporting with intervals. (B12)
11. **Language and layout models:** transformers, token classification, LiLT and LayoutLM, a
    small LLM with grounding; ONNX export and quantisation. (B11)
12. **Back-end engineering:** FastAPI, PostgreSQL, Alembic migrations, job queues, idempotency,
    locking, audit logs. (B13)
13. **Security and operations:** threat modelling, password hashing, TLS, containers with
    least privilege, CVE scanning, SBOM, backups and restore drills. (B14)
14. **Human-in-the-loop systems:** review as a feature; learning only from confirmed data;
    measuring what reviewers would do. (B10, B13)

**A good way to study the project:** pick an ADR, then
1. read its *Context* and *Alternatives*;
2. guess the decision;
3. read the decision and the measured consequences;
4. open the files it names and the experiment or script that measured it.

---

# Part D: glossary

| Term | Meaning |
|---|---|
| **Agreement** | The weighted share of OCR views whose reading matches the chosen word (1.0 means all agree) |
| **Seen agreement** | The same, counting only the views that read the word at all |
| **Voter** | A second OCR engine (RapidOCR) whose reading counts in the vote with weight 2 |
| **Consensus** | Choosing each word's text from several readings |
| **Domain** | Where confidence is judged: text layer, invoice OCR, receipt OCR, other OCR |
| **Calibrated** | Of the fields scored p, about p are right |
| **ECE** | Expected calibration error: the average gap between confidence and accuracy |
| **AUROC** | The probability that a random right field scores higher than a random wrong one |
| **Clopper–Pearson** | An exact upper bound on an error rate from k errors in n |
| **Rule of three** | With 0 errors in n, the 95% upper bound is about 3/n |
| **Micro / macro F1** | F1 pooled over all fields, or averaged per field |
| **Frozen / spent split** | A test split locked by hash and run once; after that, it is used up |
| **Grounded** | A model's value found in the page's actual words |
| **Proposer** | A model allowed to suggest values under the ADR-0052 contract |
| **Retake / review / accept** | The three decisions (see A1) |
| **R-ARITH-002** and so on | Named validation rules (see B7) |
| **R-SUP-001** | The supplier memory confirms a known supplier (ADR-0064) |
| **Text layer** | The real text inside a digital PDF, as opposed to pixels |
| **Homography** | The 3×3 transform that flattens a photographed page |
| **SBOM** | Software bill of materials: everything inside the image, with versions and licences |
| **Idempotent** | Doing it twice has the same effect as doing it once |
