# Market and open-source research: invoice / receipt extraction

Date checked: **2026-10-22**. Scope: open-source projects and commercial products similar to DocuMind
(local-first, CPU-only, Tesseract multi-view consensus, rule-based candidates -> resolver,
arithmetic validation, evidence boxes, review page, FastAPI + PostgreSQL + Procrastinate,
evaluation harness with bootstrap CIs).

How facts were checked:

- GitHub stars, licence (SPDX id reported by GitHub) and last push date come from the public GitHub REST API
  (`api.github.com/repos/...`) on 2026-10-22. Star counts are a snapshot and will drift.
- Model-weight and dataset licences were checked on the Hugging Face model/dataset card or the project README.
  GitHub's licence field covers **code only**; weights can carry different terms (see Surya/Marker, LayoutLMv3).
- Commercial product features come from each vendor's own public page or docs. "Not stated" means the page
  checked did not mention it, not that the product lacks it.
- Anything marked **not verified** was not confirmed from a primary source.

---

## 1. Open-source comparison

Licence key: green-light for an Apache-2.0 project = Apache-2.0 / MIT / BSD / CC-BY-4.0 (data).
Flags: **GPL/AGPL** (copyleft), **NC** (non-commercial), **RAIL-M** (use-restricted weights), **custom**.

| Project | What it is | Code licence | Weights / data licence | Stars / last push | CPU-friendly? | Relevance to DocuMind |
|---|---|---|---|---|---|---|
| [tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | Classic LSTM OCR engine (current DocuMind engine) | Apache-2.0 | tessdata_best Apache-2.0 | 77.1k / 2026-10-22 | Yes | Baseline. Keep as one voter. |
| [RapidAI/RapidOCR](https://github.com/RapidAI/RapidOCR) | PaddleOCR models converted to ONNX; runs on ONNX Runtime / OpenVINO / others | Apache-2.0 | README: PaddleOCR-derived models Apache-2.0 (MODEL_LICENSES.md) | 8.3k / 2026-10-22 | Yes (ONNX Runtime CPU) | Strongest candidate for a second OCR engine in the consensus vote. |
| [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | OCR (PP-OCRv5/v6), PP-StructureV3 layout/tables, PaddleOCR-VL 0.9B | Apache-2.0 | Apache-2.0 (per README) | 91.5k / 2026-09-16 | Yes for PP-OCR (OpenVINO/ONNX listed); VL model is heavier | Table structure (PP-StructureV3) for line items; PP-OCR via RapidOCR is lighter to install. |
| [mindee/doctr](https://github.com/mindee/doctr) | Detection (DBNet, LinkNet, FAST) + recognition (CRNN, SAR, MASTER, ViTSTR, PARSeq, VIPTR); has a KIE predictor | Apache-2.0 | Pretrained weights: not verified separately | 6.4k / 2026-10-21 | Works on CPU (PyTorch); not benchmarked here | Third OCR engine option; PARSeq/CRNN recognisers useful for amount-cell re-reads. |
| [felixdittrich92/OnnxTR](https://github.com/felixdittrich92/OnnxTR) | ONNX-only runtime for docTR models | Apache-2.0 | as docTR (not verified) | 198 / 2026-10-09 | Yes (ONNX) | Lighter way to run docTR models without PyTorch at inference. |
| [JaidedAI/EasyOCR](https://github.com/JaidedAI/EasyOCR) | CRAFT detector + CRNN recogniser, 80+ languages | Apache-2.0 | not verified | 30.1k / 2025-12-05 | Slow-ish on CPU (not measured here) | Bake-off contender; activity has slowed. |
| [datalab-to/surya](https://github.com/datalab-to/surya) | OCR, layout, reading order, tables | Apache-2.0 | **RAIL-M (modified)**: free for research, personal, startups < $5M funding/revenue; otherwise paid | 21.5k / 2026-10-22 | Text-line detection on torch; OCR/layout/tables need vLLM or llama.cpp backend | **Flag**: weight terms are not permissive. OK for a private experiment only. |
| [datalab-to/marker](https://github.com/datalab-to/marker) | PDF -> Markdown/JSON using Surya | Apache-2.0 | **RAIL-M (modified)**, same thresholds as Surya | 40.6k / 2026-10-22 | README: works on CPU, `fast` mode optimised for CPU | Same flag. Not a fit for invoice field extraction. |
| [docling-project/docling](https://github.com/docling-project/docling) | Document conversion: layout, reading order, tables, optional VLM (GraniteDocling) | MIT | Models in [docling-ibm-models](https://github.com/docling-project/docling-ibm-models) (MIT code); GraniteDocling licence **not verified** | 69.3k / 2026-10-22 | README claims local/air-gapped use; CPU speed not verified | Good reference for a canonical document IR and table structure. Heavy for receipts. |
| [Unstructured-IO/unstructured](https://github.com/Unstructured-IO/unstructured) | Partition docs into elements for RAG/ETL | Apache-2.0 | n/a | 15.6k / 2026-10-22 | Yes (hi-res mode heavier) | Low: targets RAG chunking, not field extraction. |
| [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | PDF -> Markdown/JSON, multiple tiers | **Custom**: "MinerU Open Source License", Apache-2.0 based with additional conditions (GitHub reports NOASSERTION) | not verified | 82.3k / 2026-10-19 | Basic tier ONNX on CPU | **Flag**: custom licence needs legal read before use. |
| [allenai/olmocr](https://github.com/allenai/olmocr) | VLM-based PDF linearisation | Apache-2.0 | not verified | 19.8k / 2026-03-25 | No (designed for GPU VLM inference; not verified on CPU) | Low for CPU-only inference. |
| [facebookresearch/nougat](https://github.com/facebookresearch/nougat) | Academic-paper OCR to Markdown | MIT | not verified | 10.1k / 2025-02-21 | Slow on CPU (not measured) | Low: tuned for scientific papers; inactive. |
| [clovaai/donut](https://github.com/clovaai/donut) | OCR-free encoder-decoder; CORD/receipt fine-tunes | MIT | not verified | 6.9k / 2024-07-11 | Feasible but slow (not measured) | Educational contrast to OCR+layout; can hallucinate values with no evidence box, which conflicts with DocuMind's evidence rule. |
| [microsoft/unilm](https://github.com/microsoft/unilm) (LayoutLM family) | LayoutLM v1/v2/v3, LayoutXLM | MIT (repo) | **LayoutLMv3 weights CC-BY-NC-SA-4.0 (NC)** per HF card | 22.2k / 2026-09-21 | Base models run on CPU | **Flag**: v3 weights are non-commercial. LiLT avoids this. |
| [jpWang/LiLT](https://github.com/jpWang/LiLT) | Language-independent layout transformer (pairs with RoBERTa / XLM-R) | MIT | HF `SCUT-DLVCLab/lilt-roberta-en-base`: MIT | 371 / 2022-10-31 | Base size runs on CPU | Already chosen. Repo inactive; use the Hugging Face `transformers` implementation. |
| [invoice-x/invoice2data](https://github.com/invoice-x/invoice2data) | Template (YAML/JSON + regex) per supplier; lines and tables plugins; OCR via tesseract, ocrmypdf, docTR, paddleocr | MIT | n/a | 2.2k / 2026-10-21 | Yes | Closest match to "supplier memory". DocuMind can learn templates instead of hand-writing them. |
| [naiveHobo/InvoiceNet](https://github.com/naiveHobo/InvoiceNet) | Neural field extractor for invoices (CloudScan-style) | MIT | n/a | 2.7k / 2024-05-03 | Yes (small TF model) | Historical reference; inactive. |
| [katanaml/sparrow](https://github.com/katanaml/sparrow) | Vision-LLM extraction platform (Qwen-VL, Mistral, etc.) with JSON-schema validation | **GPL-3.0** (dual commercial licence) | various | 5.2k / 2026-10-08 | README: CPU significantly slower, suggests <= 7B | **Flag GPL**. Idea worth copying: per-field validation flag. |
| [NanoNets/docext](https://github.com/NanoNets/docext) | VLM-based on-prem extraction toolkit | Apache-2.0 | depends on chosen VLM | 2.1k / 2026-03-17 | GPU-oriented (not verified on CPU) | Low for CPU inference. |
| [studio-dots-ai/dots.ocr](https://github.com/studio-dots-ai/dots.ocr) | VLM document parser | MIT | not verified | 9.2k / 2026-03-24 | GPU-oriented (not verified) | Low for CPU inference. |
| [google/langextract](https://github.com/google/langextract) | LLM-based extraction with source grounding (char spans) | Apache-2.0 | depends on LLM | 39.0k / 2026-10-17 | Depends on LLM | Idea: every value grounded to source, like DocuMind evidence boxes. |
| [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | Self-hosted document archive; OCR via OCRmyPDF; suggestions from a non-LLM ML model trained on your own documents | **GPL-3.0** | n/a | 47.0k / 2026-10-22 | Yes | **Flag GPL** (do not copy code). Pattern to copy: learn correspondent/tags from user-accepted assignments. |
| [ocrmypdf/OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) | Adds Tesseract text layer to PDFs | MPL-2.0 (weak copyleft, file-level) | n/a | 35.1k / 2026-10-12 | Yes | Optional: searchable-PDF export. MPL is usually compatible as an unmodified dependency. |
| [firefly-iii/data-importer](https://github.com/firefly-iii/data-importer) | Bank/CSV importer for Firefly III | **AGPL-3.0** | n/a | 849 / 2026-10-21 | n/a | Low; downstream integration target only. **Flag AGPL**. |
| [ReceiptManager/receipt-parser-legacy](https://github.com/ReceiptManager/receipt-parser-legacy) | Tesseract + regex/fuzzy receipt parser (market names, totals) | Apache-2.0 | n/a | 853 / 2024-08-28 | Yes | Small, readable reference for receipt heuristics; inactive. |
| [microsoft/table-transformer](https://github.com/microsoft/table-transformer) | DETR-based table detection + structure (PubTables-1M) | MIT | weights licence not verified | 2.9k / 2024-06-24 | Slow-ish on CPU (not measured) | Option for line-item table structure; inactive. |
| [HumanSignal/label-studio](https://github.com/HumanSignal/label-studio) | Labelling UI; ML backend for pre-annotation / active learning | Apache-2.0 | n/a | 28.5k / 2026-10-22 | Yes | Use to label LiLT training data rather than building a labeller. |
| [cleanlab/cleanlab](https://github.com/cleanlab/cleanlab) | Find label errors / data quality issues | Apache-2.0 | n/a | 11.7k / 2026-01-13 | Yes | Audit the frozen test split and reviewer labels for mistakes. |

### Datasets

| Dataset | Content | Licence | Notes |
|---|---|---|---|
| [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2) ([repo](https://github.com/clovaai/cord)) | 1,000 Indonesian receipts (800/100/100), menu items (name, count, unit price, price), subtotal, tax, total, word boxes | CC-BY-4.0 | Best licence fit for receipts; good for LiLT line-item tagging. |
| [FATURA](https://zenodo.org/records/10371464) ([paper](https://arxiv.org/abs/2311.11856)) | 10,000 invoice images, 50 layouts | CC-BY-4.0 (Zenodo record) | Template-generated: good for layout learning, not for real-world variety. |
| [DocILE](https://docile.rossum.ai/) ([repo](https://github.com/rossumai/docile)) | 6,680 annotated + 100k synthetic + ~1M unlabelled business docs; tasks KILE and LIR | Code MIT; **dataset licence not verified** (access by request form, research purposes) | Most relevant benchmark design (field localisation + line-item recognition). Treat data as research-only until terms are read. |
| [SROIE (ICDAR 2019)](https://arxiv.org/abs/2103.10213) ([community copy](https://github.com/zzzDavid/ICDAR-2019-SROIE)) | 1,000 scanned receipts (community copy describes 600 train/val + 400 test); company, date, address, total | **Not verified** (community repo is MIT for code; data terms unclear) | Widely used, but do not ship anything trained on it until terms are confirmed. |

---

## 2. Commercial products: features they emphasise

Sources are vendor pages checked on 2026-10-22. "Not stated" = not on the page checked.

| Product | Per-field confidence | Boxes / geometry | Review UI / HITL | Learns from corrections | Vendor / master-data | Duplicate / fraud | Line items |
|---|---|---|---|---|---|---|---|
| [AWS Textract AnalyzeExpense](https://docs.aws.amazon.com/textract/latest/dg/invoices-receipts.html) | Yes (on Type, LabelDetection, ValueDetection) | Yes (bounding box + polygon for label and value) | Not on page (AWS has separate A2I service, not checked) | Not stated | Standard taxonomy maps "bill number / invoice number / receipt number" to `INVOICE_RECEIPT_ID`; vendor name found even from logo | Not stated | Yes (`EXPENSE_ROW`, ITEM, QUANTITY, PRICE, UNIT_PRICE, PRODUCT_CODE) |
| [Azure Document Intelligence prebuilt-invoice](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/invoice) | Yes (in JSON output) | Yes | Studio for viewing results | Custom template / neural models (separate) | Not stated | Not stated | Yes; 27 languages; invoices, utility bills, sales/purchase orders |
| [Google Document AI Invoice / Expense parsers](https://docs.cloud.google.com/document-ai/docs/processors-list) | Not stated on page checked | not checked | Not stated for these processors | "Uptraining" supported on some versions | "Enriched" supplier name/address/phone | Not stated | Yes (amount, description, product code, quantity, unit, unit price) |
| [Mindee](https://www.mindee.com/) | Yes: "Every extracted value comes with a confidence level" | not checked | Low-confidence values to human validation | "continuous learning"; enrich model with validated documents | Not stated | Not stated | Yes, tables across pages |
| [Rossum](https://rossum.ai/) | Not stated | not checked | "fast AI human collaboration" | "continuous learning from user feedback" | Cross-validate against master data, ERPs, business rules | Not stated | Not stated on homepage |
| [Veryfi](https://www.veryfi.com/) | Not stated | not checked | Not stated | Not stated | Data enrichment mentioned | "Not a duplicate" check; fraud/risk signals | "Line items sum" check |
| [Nanonets](https://nanonets.com/) | "Confidence scores decide when the agent acts autonomously and when it asks a human" | not checked | Approval gates routed to Slack/Teams/email | "Every human input ... leads to learning" | ERP integrations (SAP, NetSuite, QuickBooks) | Not stated | Yes (line-item matching/reconciliation) |
| [Klippa](https://www.klippa.com/en/ocr/financial-documents/invoices/) | Not stated | not checked | "Human in the Loop Review" | Not stated | Chamber of Commerce matching; company info API | Image-forensics fraud checks (copy-move, metadata); duplicate article only | SKU-level line items |

Common themes across vendors: (1) per-field confidence that drives auto-accept vs. human review, (2) a
review step whose corrections feed back into the model, (3) cross-checks against outside knowledge (vendor
master data, prior documents, duplicates), (4) arithmetic checks on line items. DocuMind already has (4) and the
evidence-box half of (1)/(2); the gaps are mostly calibrated confidence, a correction store, and memory across
documents.

---

## 3. Ranked improvements for DocuMind

Ranked by (value to DocuMind's stated goals) / (effort + risk). Effort: S = days, M = 1-2 weeks, L = several weeks.

### 1. Supplier memory (learned per-supplier profile)
- **What:** A `supplier_profile` table keyed by a normalised supplier identity (VAT/tax ID first, then fuzzy name).
  Store, from reviewer-accepted documents only: document-number shape (e.g. regex learned from examples such as
  prefix + digit count), usual currency, VAT ID, typical label words used, and last N document numbers.
  Use it to (a) run the per-supplier document-number check DocuMind needs, (b) add a resolver bonus for
  candidates that match the learned shape, (c) flag out-of-sequence or unseen-format numbers for review.
- **Why:** invoice2data proves per-supplier templates work but they are hand-written; Rossum sells master-data
  cross-validation; Paperless-ngx learns assignments from user decisions. A learned profile gets the benefit
  without hand-written templates.
- **Effort:** M. **Risk:** low-medium (a wrong early profile can bias the resolver; only learn from reviewed docs,
  require >= k examples before it influences anything, and never auto-accept on profile match alone).
- **Licence:** no new dependency (`rapidfuzz` MIT if fuzzy matching is wanted; verify version).
- **Touches:** `storage/models.py` + new migration, `extraction/resolver.py`, `validation/rules.py`, ADR 0026/0027.

### 2. Correction store (capture every reviewer edit as labelled data)
- **What:** When a reviewer changes a value on the review page, save (document, field, predicted value, predicted box,
  corrected value, corrected box, reviewer, timestamp, pipeline version). Never overwrite the original prediction.
- **Why:** It is the input to items 1, 4, 6, 8 and 9. Mindee, Rossum and Nanonets all describe learning from
  validated documents; none of that is possible without this table.
- **Effort:** S-M. **Risk:** low.
- **Licence:** none.
- **Touches:** `storage/models.py` + migration, `api/app.py`, `web/` review page, ADR 0015.

### 3. Duplicate detection
- **What:** On acceptance, check (supplier identity, document number) for exact duplicates, and (supplier, total,
  date) within a window for near duplicates; optionally a perceptual hash of the page image to catch the same
  photo submitted twice.
- **Why:** Veryfi lists "Not a duplicate" as a core integrity check; duplicate invoices are a common AP failure.
- **Effort:** S. **Risk:** low (flag for review, never auto-reject).
- **Licence:** `imagehash` is BSD-2 (verify before adding); or implement a small dHash with Pillow/numpy.
- **Touches:** `validation/rules.py`, `storage/db.py`, review page flag.

### 4. Calibrated confidence and an explicit auto-accept policy
- **What:** Turn resolver scores into calibrated probabilities (isotonic or Platt scaling fitted on the dev split,
  never the frozen test split). Report reliability diagrams and expected calibration error (ECE) in the harness.
  Then set per-field thresholds for "auto-accept" vs "review" and report the straight-through rate at a target
  precision, with bootstrap CIs.
- **Why:** Every vendor that mentions confidence uses it to route work. DocuMind's arithmetic confirmation is
  a strong signal; calibration says how strong.
- **Effort:** M. **Risk:** medium (small dev set gives noisy calibration; bootstrap CIs make that visible).
- **Licence:** scikit-learn BSD-3 (already common; verify if not present).
- **Touches:** `evaluation/harness.py`, `evaluation/stats.py`, `extraction/resolver.py`, ADR 0008.

### 5. OCR engine bake-off and a second consensus voter
- **What:** Add an `OcrEngine` adapter for RapidOCR (ONNX Runtime, Apache-2.0 code and models) and optionally
  OnnxTR/docTR (Apache-2.0). Run the existing OCR metrics on the frozen split per engine, per view, and for
  combinations in the word-level vote. Keep Tesseract.
- **Why:** Multi-view consensus is only as diverse as its voters; a different model family should make
  different errors. The bake-off is measurable with the existing harness.
- **Effort:** M. **Risk:** medium (word-box alignment across engines; extra install size; CPU time per page).
- **Licence:** RapidOCR / PaddleOCR / docTR / OnnxTR all Apache-2.0. **Avoid Surya/Marker weights**
  (RAIL-M with revenue thresholds) and **MinerU** (custom licence) in shipped code.
- **Touches:** `ocr/base.py`, new `ocr/rapidocr.py`, `ocr/multiview.py`, `ocr/consensus.py`, `evaluation/ocr_metrics.py`, ADR 0005/0023.

### 6. LiLT as a candidate scorer, not a replacement
- **What:** Fine-tune LiLT (`SCUT-DLVCLab/lilt-roberta-en-base`, MIT) on the RTX 4060 as a token classifier
  (BIO tags for supplier, doc number, dates, amounts, line-item cells). At inference on CPU, use its
  probabilities as one more feature in the existing candidates -> resolver step. Arithmetic validation and
  evidence boxes stay the final authority.
- **Why:** Keeps DocuMind's guarantees (every value has a box, sums must match) while learning layout cues
  rules miss. Training data: DocuMind's own synth generator, CORD (CC-BY-4.0), FATURA (CC-BY-4.0), and
  corrections from item 2.
- **Effort:** L. **Risk:** medium-high (domain shift from CORD/FATURA; CPU latency of a base transformer;
  must show a CI-separated gain on the frozen split before merging).
- **Licence:** LiLT weights MIT; `transformers` Apache-2.0. **Do not use LayoutLMv3 weights** (CC-BY-NC-SA-4.0).
  Do not train shipped models on SROIE or DocILE until their terms are confirmed.
- **Touches:** `extraction/candidates.py`, `extraction/resolver.py`, `extraction/model.py`, ADR 0020/0021.

### 7. DocILE-style metrics in the harness
- **What:** Add field-localisation scoring (prediction counts only if field type matches and the box overlaps the
  ground-truth location) and line-item recognition scored by maximum matching between predicted and true rows,
  following the DocILE benchmark's described method. Keep exact-value accuracy as well.
- **Why:** Rewards correct evidence boxes, not just correct strings, which is DocuMind's selling point.
  Row-matching avoids penalising line-item order differences.
- **Effort:** M. **Risk:** low.
- **Licence:** reimplement from the description; DocILE code is MIT if reused.
- **Touches:** `evaluation/fields.py`, `evaluation/harness.py`, ADR 0014.

### 8. Review-queue prioritisation (active learning lite)
- **What:** Order the review queue by uncertainty: low calibrated confidence, disagreement between OCR views or
  engines, arithmetic that only balances after a re-read, or a supplier-profile mismatch. Show "why flagged"
  on the review page.
- **Why:** Nanonets and Mindee route by confidence; in active learning, labelling the most uncertain items first
  gives more training value per reviewer minute.
- **Effort:** M. **Risk:** low.
- **Licence:** none.
- **Touches:** `jobs/tasks.py`, `api/app.py`, `web/`, `storage/models.py`.

### 9. Live accuracy dashboard from reviewed documents
- **What:** A page showing, over time and per pipeline version: per-field correction rate, straight-through
  rate, arithmetic-confirmed rate, per-supplier error rate, with bootstrap CIs from `evaluation/stats.py`.
- **Why:** Turns the review stream into a continuous evaluation set (complementing, never replacing, the frozen
  test split). Makes regressions visible.
- **Effort:** S-M. **Risk:** low (watch for selection bias: reviewed docs are not a random sample).
- **Licence:** none if server-rendered SVG; any chart library must be checked.
- **Touches:** `web/`, `api/app.py`, `evaluation/stats.py`, ADR 0017.

### 10. Label evidence alongside value evidence
- **What:** For each field, also store the box of the label that justified it ("Invoice No.", "Total"), as Textract
  returns `LabelDetection` and `ValueDetection` separately. Draw both on the review page.
- **Why:** Reviewers see why a value was picked; it also gives supplier memory (item 1) the label words per supplier.
- **Effort:** S. **Risk:** low.
- **Touches:** `extraction/labels.py`, `extraction/serialize.py`, `web/` review page.

### 11. Label-quality audit of the frozen split
- **What:** Run cleanlab-style checks (or simple disagreement between pipeline versions and labels) to find
  likely annotation errors in dev/test labels; fix with a logged changelog.
- **Why:** Bootstrap CIs assume labels are right; a few wrong labels can hide or invent gains.
- **Effort:** S. **Risk:** low (never edit test labels to fit a model; record each change).
- **Licence:** cleanlab Apache-2.0.
- **Touches:** `evaluation/`, test data docs.

### 12. Table-structure model for line items (experiment only)
- **What:** Try PP-StructureV3 (Apache-2.0) or Table Transformer (MIT code, weights licence not verified) to
  propose row/column cells, used as candidates for the existing line-item logic and arithmetic check.
- **Why:** Most vendors extract line items as tables; DocuMind's rule approach may struggle with multi-line
  descriptions and unusual column orders.
- **Effort:** L. **Risk:** high (CPU latency, receipts often have no ruled table, extra dependencies).
- **Touches:** `extraction/line_items.py`, ADR 0006.

---

## 4. "Fun" projects that also teach ML

Each is tied to a ranked item above so learning time also moves DocuMind forward.

1. **Supplier memory from scratch (item 1):** teaches entity resolution (fuzzy matching, thresholds), and why
   you only learn from trusted labels. Experiment: how many examples before a learned doc-number shape beats
   no shape, measured on the frozen split.
2. **Correction loop simulator (items 2 + 6):** replay the dev split as if a reviewer corrected errors one
   document at a time; retrain or refit the resolver weights every N corrections; plot accuracy vs number of
   corrections. Teaches learning curves and data leakage (keep test documents out).
3. **Calibration lab (item 4):** plot a reliability diagram before/after isotonic regression; compute ECE;
   pick a threshold for 99% precision on totals and see the straight-through rate it buys.
4. **OCR engine bake-off (item 5):** Tesseract vs RapidOCR vs docTR on CER/WER and on downstream field accuracy;
   then test whether 2-engine voting beats each engine alone. Teaches ensembles and error diversity.
5. **LiLT on the RTX 4060 (item 6):** token classification, BIO tagging, class imbalance, mixed-precision
   training in 8 GB, then ONNX export / dynamic quantisation for CPU and measuring the latency/accuracy trade.
6. **Uncertainty-ranked review (item 8):** compare "random order" vs "most uncertain first" review on a
   simulated queue; count how many errors are caught in the first 20 reviews.
7. **Live accuracy dashboard (item 9):** bootstrap CIs on a moving window; teaches why a small window gives
   wide intervals and how selection bias affects reviewed-only metrics.

---

## 5. Things not verified (and what to check)

- DocILE dataset licence and SROIE data terms: read the access form / competition terms before any use beyond research.
- GraniteDocling, docTR pretrained weights, Table Transformer weights, Donut fine-tuned weights, EasyOCR weights: weight licences not checked.
- Google Document AI confidence and human review: not described on the processors page checked (Google has other docs not reviewed here).
- CPU speed claims for any engine: none measured here; the bake-off (item 5) should measure them on DocuMind's own hardware.
- Commercial vendor features listed as "Not stated" may exist on other pages.

---

## 6. Sources (all checked 2026-10-22)

GitHub repository metadata (stars, licence SPDX, last push) via `https://api.github.com/repos/<owner>/<repo>`:

- https://github.com/tesseract-ocr/tesseract
- https://github.com/tesseract-ocr/tessdata_best
- https://github.com/RapidAI/RapidOCR
- https://github.com/PaddlePaddle/PaddleOCR
- https://github.com/PaddlePaddle/PaddleX
- https://github.com/mindee/doctr
- https://github.com/felixdittrich92/OnnxTR
- https://github.com/JaidedAI/EasyOCR
- https://github.com/datalab-to/surya
- https://github.com/datalab-to/marker
- https://github.com/docling-project/docling
- https://github.com/docling-project/docling-ibm-models
- https://github.com/Unstructured-IO/unstructured
- https://github.com/opendatalab/MinerU
- https://github.com/allenai/olmocr
- https://github.com/facebookresearch/nougat
- https://github.com/clovaai/donut
- https://github.com/microsoft/unilm
- https://github.com/jpWang/LiLT
- https://github.com/invoice-x/invoice2data
- https://github.com/naiveHobo/InvoiceNet
- https://github.com/katanaml/sparrow
- https://github.com/NanoNets/docext
- https://github.com/studio-dots-ai/dots.ocr
- https://github.com/google/langextract
- https://github.com/paperless-ngx/paperless-ngx
- https://github.com/ocrmypdf/OCRmyPDF
- https://github.com/firefly-iii/data-importer
- https://github.com/ReceiptManager/receipt-parser-legacy
- https://github.com/microsoft/table-transformer
- https://github.com/HumanSignal/label-studio
- https://github.com/cleanlab/cleanlab
- https://github.com/clovaai/cord
- https://github.com/zzzDavid/ICDAR-2019-SROIE
- https://github.com/rossumai/docile

Model and dataset cards / pages:

- https://huggingface.co/SCUT-DLVCLab/lilt-roberta-en-base (MIT)
- https://huggingface.co/microsoft/layoutlmv3-base (CC-BY-NC-SA-4.0)
- https://huggingface.co/datasets/naver-clova-ix/cord-v2 (CC-BY-4.0, 800/100/100)
- https://zenodo.org/records/10371464 (FATURA, CC-BY-4.0)
- https://arxiv.org/abs/2311.11856 (FATURA paper)
- https://docile.rossum.ai/ (DocILE)
- https://arxiv.org/abs/2103.10213 (SROIE competition report)
- https://raw.githubusercontent.com/paperless-ngx/paperless-ngx/main/docs/usage.md (Paperless-ngx suggestions)

Commercial:

- https://docs.aws.amazon.com/textract/latest/dg/invoices-receipts.html
- https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/invoice
- https://docs.cloud.google.com/document-ai/docs/processors-list
- https://www.mindee.com/
- https://rossum.ai/
- https://www.veryfi.com/
- https://nanonets.com/
- https://www.klippa.com/en/ocr/financial-documents/invoices/
