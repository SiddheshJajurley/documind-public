# ADR-0005: Tesseract as the Phase 1 OCR baseline; choose the default by a measured bake-off

- **Status:** Accepted on 2026-10-21 (decision M-4 approved)
- **Date:** 2026-10-21

## Context

- OCR must run on the CPU-only development laptop.
- It must return boxes and confidences, be permissively licensed, and not fight PyTorch for
  dependencies.
- We have no measurements on our documents yet, and no published benchmark covers our mix of
  documents and hardware.

## Alternatives

| Engine | License [V] | Boxes and confidence | Dependency cost | Notes |
|---|---|---|---|---|
| **Tesseract 5.5.3** | Apache-2.0 [OCR-6] | Word boxes and `conf` in TSV [OCR-6] | A system binary (`apt`, or the UB Mannheim installer); pytesseract is Apache-2.0 [OCR-7] | The classic baseline; CPU; no deep-learning framework |
| RapidOCR 3.10.0 | Apache-2.0; PP-OCRv6 ONNX models under the upstream Apache terms [OCR-9] | Line boxes and scores (word level unverified) | onnxruntime plus `opencv-python-headless` | PaddleOCR's models **without** the PaddlePaddle framework |
| docTR 1.1.0 | Apache-2.0 [OCR-8] | Word-level confidence; page/block/line/word tree | PyTorch (already in our stack); needs non-headless `opencv-python` | Separate detection and recognition models, which is great for learning; fine-tunable in PyTorch; recognition models mostly trained on a French vocabulary [OCR-8] |
| PaddleOCR 3.7.0 | Apache-2.0; PP-OCRv5 weights apache-2.0 [OCR-1, OCR-2] | Line polygons and `rec_scores`; orientation and unwarping modules [OCR-1] | A second deep-learning framework; its docs recommend a clean environment [OCR-3] | Strongest feature set; highest install risk next to PyTorch |
| EasyOCR 1.7.2 | Apache-2.0 [OCR-10] | Box, text, confidence | PyTorch | No release since 2024-09; not a default |
| Surya 0.22.1 | Code Apache-2.0; **weights restricted** (revenue, funding and competition clauses) [OCR-11] | Lines, layout | Needs an inference server | Excluded by ADR-0019 |

## Decision

1. **Phase 1:** Tesseract behind the `OcrEngine` interface.
2. **Phase 2 (E01):** add RapidOCR and docTR as optional extras and run the bake-off. Native
   PaddleOCR is added only if E01 shows that its orientation or unwarping modules fix errors the
   others cannot.
3. **The default engine is chosen by data:** numeric-token accuracy and CER on bench-v0 dev, within
   an agreed CPU latency budget.

## Rationale

- Tesseract is the cheapest honest baseline: no model downloads, no framework, word-level boxes.
- Starting with a known-weak baseline is the point. Every later engine must beat it on our data,
  and the `OcrEngine` interface is proven by two or more adapters before Phase 3.

## Consequences

- An OCR conformance suite exists from Phase 1.3.
- Line-level engines need `granularity="line"` or `"estimated"` evidence (proposal E.2).

## Verified facts relied on

OCR-1, OCR-2, OCR-3, OCR-6, OCR-7, OCR-8, OCR-9, OCR-10, OCR-11.

## Reconsider when

- E01 shows no CPU engine is workable on your documents. Then GPU OCR becomes part of the basic
  pipeline, and ADR-0002's CPU-first rule needs revisiting.
- Or a new permissively licensed engine appears that beats the default on E01.

## Validating experiment

**E01** (top-5 risk #2): 30 pages with line-level gold transcriptions; Tesseract vs RapidOCR vs
docTR on the development laptop's CPU; numeric-token accuracy, CER, and seconds per page.
