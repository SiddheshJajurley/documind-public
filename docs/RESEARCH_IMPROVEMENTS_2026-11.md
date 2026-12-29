# Research: improving accuracy on real and unfamiliar documents (2026-11-02)

A web research pass, made while bench-real dev was re-measured. Its question: what most raises
accuracy on **real and unfamiliar** documents without breaking the zero-accepted-wrong policy,
within our constraints? The constraints are: CPU in production, at most an 8 GB GPU for training,
licences per ADR-0019, and nothing in the cloud.

Numbers are quoted from the source named next to them. **Labels used below:**
- **"verified"**: the licence was read on the primary page;
- **"search-reported"**: the number came from a search summary and must be checked before we rely
  on it;
- **(pre-2024)**: older work.

Nothing here is measured by us yet. Each item ends in an experiment.

## What we already have (correcting the research's assumptions)

- **RapidOCR 3.10 with PP-OCRv6 small is already our second OCR engine** (see the bench reports'
  OCR line). The research's "upgrade to PP-OCRv6" is done.
  - What remains: weigh it against Tesseract per document type. One 2026 study reports CER on CORD
    of ~0.80 for Tesseract against ~0.48 for PaddleOCR (search-reported).
- **Qwen3.5-2B is our local LLM**, run text-only from a GGUF file.
  - The research reports that the model is natively multimodal: Apache-2.0 (verified), OCRBench
    85.4, CC-OCR 75.8 (Qwen card).
  - Using it on page images needs its vision projector (an `mmproj` GGUF) in llama.cpp. Not yet
    tried; CPU speed unknown.

## Key findings

1. **Calibration under shift is the real safety risk, and it is fixable.** Our 3.6% wrong among
   fields kept at 0.925 on real data matches the literature: post-hoc calibration "can fail under
   even a mild shift" (Ovadia et al., NeurIPS 2019).
   - **ExtractConf (2026, invoices):** the strongest correctness signals are "is the value grounded
     in the OCR text" (AUC 0.896 alone) and agreement between independent readers.
     - All 40 features together: AUC 0.928.
     - Moved to CORD unchanged: AUC 0.858. Recalibrated on CORD alone: ECE 0.237 → 0.025.
   - **VerifyDoc (2026, Apache-2.0 code per the paper):** fit the score and its threshold on
     separate **document-level** splits, and account for fields of one document not being
     independent. A threshold fitted and checked on the same data breaks its error budget in up to
     95% of resplits.
   - **Lesson: recalibrate per domain** (receipts / invoices / locale), with reader agreement as a
     feature.
2. **Unseen layouts collapse for everyone.** FATURA's own baselines fall from F1 88% on seen
   templates to 56.3% on unseen (OCR-based hybrid). The rules stay the gate; models only propose.
3. **LiLT is a sound Phase 5 choice, in its multilingual variant.**
   - `lilt-infoxlm-base` is MIT (verified), 0.3B parameters; CORD F1 0.9607 for LiLT (paper,
     pre-2024).
   - Its multilingual text side should help with Indonesian CORD.
   - Our kit currently uses `lilt-roberta-en-base`.
4. **Excluded by licence:** LayoutLMv3 / LayoutXLM (CC BY-NC-SA), Nougat weights (CC-BY-NC),
   Qwen2.5-VL-3B (Qwen Research Licence), PaliGemma (Gemma terms), DocTr and DocGeoNet ("contact for
   commercial use").
   - GeoLayoutLM (CORD 97.97, search-reported) has Apache-2.0 code, but its weight licence is
     unverified.
   - DocILE data is research-access only: not for training.
5. **Locale:** parse amounts into every interpretation, and keep one only when the currency's
   decimals (IDR 0, EUR 2) and the arithmetic leave exactly one. Otherwise send the field to
   review.
   - `price-parser` and `dateparser` are BSD-3 (verified). Babel is believed BSD-3, not
     re-verified.
   - Our "whole-unit" setting (ADR-0046) is the first half of this.

## Ranked shortlist, adapted to DocuMind's current state

Effort: S small, M medium, L large.

| # | Improvement | Addresses (measured) | Effort | Hardware | First experiment |
|---|---|---|---|---|---|
| 1 | **Per-domain recalibration with document-level splits** (receipts / invoices / locale), plus a cluster-aware threshold | ECE 0.075, 3.6% wrong kept at 0.925 on real data | S | CPU | 5-fold by document on bench-real dev: wrong-rate among kept fields, and how often it breaks the 0.5% target |
| 2 | **Agreement and grounding features in the confidence model**: Tesseract vs RapidOCR, rules vs LLM vs tagger, exact OCR-span match, sharpness of the value's region | AUROC 0.81 on real data | S–M | CPU | Refit on CORD + FATURA dev with the new features; target AUROC > 0.9 |
| 3 | **Locale candidates → arithmetic → review**: the whole-unit setting extended to "list interpretations, keep a unique one" | "20.000" read as 20; ambiguous amounts | S | CPU | Amount-field accuracy on CORD dev before/after; count still ambiguous |
| 4 | **Label lexicon from the training labels**: Indonesian and receipt keys (PB1, service charge, "Kembali"...) mined from CORD/FATURA *train* labels, never from dev or test | Unknown labels; Indonesian receipts routed `unknown` | S | CPU | Routing and field recall on bench-real dev |
| 5 | **Cut-off test using content, not paper**: a side is cut only when *text* touches that frame edge, or when the header or total anchor is missing | 85 `document_cut_off` retakes on CORD dev | S | CPU | Precision/recall of "cut off" on hand-labelled CORD dev photos |
| 6 | **Supplier: rank the top text** (skip logo or banner text; prefer lines with a legal suffix, an address or tax-ID neighbour) | Supplier 16/40 on FATURA dev | S–M | CPU | Supplier exact-match on bench-real dev |
| 7 | **One plug-in contract for models, run with ONNX on CPU** (LLM, tagger, future models: grounded, never self-confirming) | Easy adaptation, light production | M | CPU | Export the tagger to ONNX; same outputs as PyTorch on 20 pages; ms/page |
| 8 | **Qwen3.5-2B vision as a third reader** (llama.cpp + mmproj; a value counts only when it matches OCR words) | Unseen layouts, supplier, labels | M | CPU (speed unknown) | Zero-shot on bench-real dev: per-field accuracy, agreement with the rules, s/page |
| 9 | **LiLT-infoxlm-base** instead of en-base in the Phase 5 kit, if fine-tuning happens | Unseen layouts, Indonesian | S (kit change) | 8 GB GPU | en-base vs infoxlm on FATURA unseen templates |
| 10 | **Digit-focused OCR fine-tune** (PP-OCR recognition head on rendered and real price strings, exported to ONNX) | Dropped digits | M | 8 GB GPU / CPU | CER on numeric crops from CORD |
| 11 | **UVDoc dewarping** (code MIT; weights unverified), only for strongly curved photos | Crumpled photos | M | CPU | OCR CER on curved CORD photos with/without |

Items 1–7 need no fine-tuning, and items 1–6 need no new model: they fit "accurate and
light-weight, so a model is easy to adapt" (your direction, 2026-11-02).

## Sources

The research agent's full source list (model cards, papers, repositories), kept for
re-verification:

- LiLT github.com/jpWang/LiLT, huggingface.co/SCUT-DLVCLab/lilt-infoxlm-base;
  BROS github.com/clovaai/bros
- Qwen huggingface.co/Qwen/Qwen3.5-2B, llama.cpp docs/multimodal.md
- PP-OCRv5/v6 paddleocr.ai (version3.x algorithm pages), github.com/RapidAI/RapidOCR
- Calibration: arxiv.org/abs/1906.02530 (Ovadia), arxiv.org/html/2606.24420v1 (ExtractConf),
  arxiv.org/abs/2608.14639 (VerifyDoc), arxiv.org/abs/2603.00924
- FATURA zenodo.org/records/10371464 and arXiv 2311.11856; CORD github.com/clovaai/cord
- UVDoc github.com/tanguymagne/UVDoc; Augraphy github.com/sparkfish/augraphy
- github.com/scrapinghub/price-parser, github.com/scrapinghub/dateparser
- Licence exclusions: huggingface.co/microsoft/layoutlmv3-base, huggingface.co/facebook/nougat-base,
  huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct (LICENSE), huggingface.co/google/paligemma2-3b-pt-448
