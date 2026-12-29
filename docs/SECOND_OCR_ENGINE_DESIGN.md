# A second OCR engine: RapidOCR (design, 2026-10-22)

**Why.** Losses are now mostly OCR itself: on 56 E19 photos, 94 item amounts were never read
correctly, while extraction drops nothing that OCR got right. Tesseract's misreads also
*repeat across its views* ("7.13" as "Hels" in every view), so more Tesseract views cannot
outvote them. A different engine, with a different model and different mistakes, can.

**The choice** (`docs/MARKET_AND_OSS_RESEARCH.md`, checked 2026-10-22):
- **RapidOCR 3.10.0:** PaddleOCR PP-OCR models in ONNX, run by ONNX Runtime on CPU.
- **Licences:** code Apache-2.0; models derived from PaddleOCR (Apache-2.0), with sources and
  hashes in its MODEL_LICENSES.md. Dependencies are permissive. Allowed by ADR-0019.
- **Installed:** first as an optional extra; since E25 a main dependency, because
  Tesseract + RapidOCR is the default setup. Its models ship inside the wheel (about 31 MB), so
  nothing is downloaded at run time, in Docker or not.
- **docTR / OnnxTR** (Apache-2.0 code) stays the fallback: its weight licences are not yet
  verified.

**A first look** (photo rcp-photo-1100, the faint-ink receipt):
- RapidOCR read every line right, including "7.13", "11.01" and "3 x 24.73", which Tesseract
  missed.
- **Speed:** about 3.6 s per full page (detector + recognizer), and 0.025 s per single-line crop.
- One page proves nothing; the bake-off decides.

## The adapter (`ocr/rapid.py`)

`RapidOcrEngine` implements the same `OcrEngine` interface as Tesseract, so the pipeline does not
change:
- **A page** (`psm` 3 or 11): detection and recognition with `return_word_box=True`. Each word
  becomes an `OcrWord` with its box (the axis-aligned box around its quadrilateral), its score
  as confidence, and its text line as `line_id`.
- **A line or word crop** (`psm` 7 or 8, used by the amount re-read and unread-ink recovery):
  recognition only (`use_det=False`), one word per recognised text, its box the whole crop.
- **`charset`** (a digits-only list) is not supported by RapidOCR and is ignored. The re-read
  votes across its reads anyway.
- **Thread safety:** one ONNX session per engine, serialised by a lock, as the PDF library is.

## Three ways to use it (the bake-off compares all three)

| Config | What runs |
|---|---|
| `tesseract` (now) | Tesseract, multi-view consensus (2–6 views), recovery, amount re-read |
| `rapid` | RapidOCR alone: one reading per page, plus the amount re-read with RapidOCR |
| `tesseract+rapid` | The Tesseract views **plus RapidOCR as one more voter** in the consensus. Different engines' votes count independently; the re-read uses both engines |

**The vote.** The consensus already clusters words from all views by position and votes.
RapidOCR's words join as another view, `rapid`, with weight 1 to start. Agreement is still
"views that agree / views", so a word read only by RapidOCR, against several Tesseract views,
keeps a low agreement and stays under review unless the arithmetic confirms it.

## Experiment E25: the bake-off

**Documents:**
- the 40 OCR'd bench-v0 dev documents (20 scans, 20 photos);
- 64 photos (8 scenarios × 8 receipts), half from each receipt layout;
- the frozen test split is not used.

**Measured per config:**
- fields right / wrong / missed, and micro F1;
- item rows right, quantities right, every row exact, items verified;
- the safety numbers: accepted with a wrong field, items verified but wrong;
- retake requests, and seconds per document.

**Decision rule:** the default becomes the config with the best rows and fields that does not
raise either safety number, at an acceptable time. If two configs are close, the cheaper one
wins.

## Outcome (2026-10-22, ADR-0028)

- **Default:** Tesseract + RapidOCR, with RapidOCR's vote weighted 2 (weights 1, 2, 3 tested;
  2 and 3 gave the same fields).
- **Calibrator rebuilt** on this setup's outputs: ECE 0.005, AUROC 0.965.
- **bench-v0 dev:** micro F1 0.957 → 0.978, errors 26 → 13, safety numbers still 0.
- Results: `experiments/E25-ocr-bakeoff/README.md`.

## What changes elsewhere

- `pipeline.process`, the CLI and the worker read the engine choice from `DOCUMIND_OCR` (`tesseract`,
  `rapid`, `tesseract+rapid`).
- RapidOCR became a main dependency, so the Docker image includes it.
- The setup is recorded in each output (`source.ocr`) and is part of the settings hash, so
  results stay traceable and a change of setup reads stored files again.
- **Calibration is rebuilt after the switch:** confidence learned on one engine's signals does
  not transfer to another's.
