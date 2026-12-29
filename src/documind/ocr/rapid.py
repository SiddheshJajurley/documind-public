"""RapidOCR adapter: PaddleOCR's PP-OCR models in ONNX, on CPU. Design:
docs/SECOND_OCR_ENGINE_DESIGN.md.

RapidOCR 3.10 (Apache-2.0 code; models derived from PaddleOCR, Apache-2.0, listed in its
MODEL_LICENSES.md) is a main dependency since E25 (a voter beside Tesseract by default).

It implements the same `OcrEngine` interface as Tesseract:
- a page (psm 3 or 11): detection + recognition, `return_word_box=True`; each word's box is the
  axis-aligned box around its quadrilateral, its score the confidence, its text line the
  `line_id`;
- a line or word crop (psm 7 or 8: the amount re-read, unread-ink recovery): recognition only,
  one word per recognised text, its box the whole crop;
- `charset` (a character list) is not supported by RapidOCR and is ignored.

One ONNX session per engine, used one call at a time (a lock): the pipeline's thread pool may
share an engine.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

import numpy as np

from documind.domain.geometry import BBox
from documind.ocr.base import OcrEngineError, OcrWord

LINE_MODES = (7, 8)  # Tesseract's "single line" / "single word": a crop, no detection


class RapidOcrEngine:
    name = "rapidocr"

    def __init__(self) -> None:
        try:
            from rapidocr import RapidOCR
        except ImportError as e:  # the optional extra is not installed
            raise OcrEngineError("RapidOCR is not installed: uv sync") from e
        import logging

        self._ocr = RapidOCR()
        # RapidOCR adds its own coloured handler when created: route it through the root
        # logger (JSON, redacted: documind.logs) and keep only warnings.
        rapid_log = logging.getLogger("RapidOCR")
        rapid_log.handlers[:] = []
        rapid_log.propagate = True
        rapid_log.setLevel(logging.WARNING)
        self._lock = threading.Lock()

    def version(self) -> str:
        from importlib.metadata import version

        return f"rapidocr {version('rapidocr')} (PP-OCRv6 small, onnxruntime)"

    def recognize_batch(
        self,
        images: Sequence[np.ndarray],
        psm: int,
        dpi: Sequence[int],
        charset: str | None = None,
    ) -> list[list[OcrWord]]:
        if len(images) != len(dpi):
            raise ValueError("one dpi value is needed per image")
        return [self._read(image, line=psm in LINE_MODES) for image in images]

    def _read(self, image: np.ndarray, line: bool) -> list[OcrWord]:
        with self._lock:
            # Every option, every call: RapidOCR keeps options between calls, so after one crop
            # read without detection, later pages were read without it too and gave nothing
            # (E25, the RapidOCR-only setup).
            if line:
                out = self._ocr(
                    image, use_det=False, use_cls=False, use_rec=True, return_word_box=False
                )
            else:
                out = self._ocr(
                    image, use_det=True, use_cls=True, use_rec=True, return_word_box=True
                )
        if line:
            h, w = image.shape[:2]
            texts, scores = getattr(out, "txts", None) or (), getattr(out, "scores", None) or ()
            return [
                OcrWord(text, float(score), BBox(0, 0, w, h), 0)
                for text, score in zip(texts, scores, strict=False)
                if text.strip()
            ]
        words = []
        boxes = getattr(out, "boxes", None)
        if boxes is None:  # nothing detected: RapidOCR returns a result without boxes
            return words
        word_results = getattr(out, "word_results", None) or ()
        texts, scores = getattr(out, "txts", None) or (), getattr(out, "scores", None) or ()
        for line_id, (text, score, quad) in enumerate(zip(texts, scores, boxes, strict=False)):
            line_words = word_results[line_id] if line_id < len(word_results) else ()
            if (
                isinstance(line_words, tuple | list)
                and all(isinstance(w, tuple | list) and len(w) == 3 for w in line_words)
                and line_words
            ):
                for word, word_score, word_quad in line_words:
                    if word.strip():
                        words.append(OcrWord(word, float(word_score), _box(word_quad), line_id))
            else:
                # RapidOCR could not split this line into words (it returns an empty WordInfo):
                # split the line's box across its words by character count.
                words += _split_line(text, float(score), _box(quad), line_id)
        return words

    def close(self) -> None:
        pass

    def __enter__(self) -> RapidOcrEngine:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _box(quad) -> BBox:
    xs, ys = [float(p[0]) for p in quad], [float(p[1]) for p in quad]
    return BBox(min(xs), min(ys), max(xs), max(ys))


def _split_line(text: str, score: float, box: BBox, line_id: int) -> list[OcrWord]:
    """Words of a line whose word boxes are unknown: each gets a share of the line's width
    proportional to its length (spaces included), which is close for monospaced print."""
    parts = text.split()
    if not parts:
        return []
    total = len(text.strip()) or 1
    per_char = box.width / total
    words, x = [], box.x0
    for part in parts:
        start = text.find(part, int(round((x - box.x0) / per_char)) if per_char else 0)
        x0 = box.x0 + max(start, 0) * per_char
        x1 = x0 + len(part) * per_char
        words.append(OcrWord(part, score, BBox(x0, box.y0, max(x1, x0 + 1), box.y1), line_id))
        x = x1
    return words
