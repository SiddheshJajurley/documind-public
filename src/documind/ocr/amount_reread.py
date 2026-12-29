"""Re-read amount cells one by one, and vote. Design: docs/ITEM_REREAD_DESIGN.md.

A full-page reading of a photographed receipt sometimes loses a decimal point ("477" for 4.77)
or a digit. Read on its own, enlarged, a single amount cell often comes out right. But not
always: in the spike some misreads repeated in every mode ("5.37" for 5.57), so the result
here is a *proposal*. The caller decides with the arithmetic.

Each cell is read six ways: single-line mode, plain and sharpened, each with and without a
digits-only list, and twice thresholded (Otsu, and Otsu after a light blur) for faint ink.
Word mode was much worse on these crops and is not used. A reading counts
only if it is an amount with a decimal point and two decimals; a colon or semicolon between
digits is taken as the decimal point, since in an amount column it can be nothing else.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import cv2
import numpy as np

from documind.domain.geometry import BBox
from documind.normalize.amounts import as_amount
from documind.ocr.base import OcrEngine

DIGITS = "0123456789.,:;-"
# (name, sharpen, character list, threshold). The two Otsu reads were added after the review
# page showed faint, thin amounts read as letters ("7.13" as "Hels") by every grayscale read;
# thresholded, all of them read right (docs/ITEM_REREAD_DESIGN.md, Otsu addendum).
READS = (
    ("line", False, None, None),
    ("line_sharp", True, None, None),
    ("line_digits", False, DIGITS, None),
    ("line_sharp_digits", True, DIGITS, None),
    ("line_otsu", False, None, "otsu"),
    ("line_blur_otsu", False, None, "blur_otsu"),
)
CROP_TARGET_PX = 40.0
MIN_VOTES = 2


@dataclass(frozen=True)
class CellReading:
    texts: tuple[str, ...]  # raw text of each read, in READS order
    value: Decimal | None  # the voted amount, if any
    votes: int  # how many reads (plus a consistent original) gave it


def digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def vote(texts: Sequence[str], original: str | None) -> tuple[Decimal | None, int]:
    """The value read at least MIN_VOTES times. An original reading with no decimal point
    ("477") counts as one vote for a reading with the same digits ("4.77")."""
    values = [v for v in (as_amount(t) for t in texts) if v is not None]
    counts = Counter(values)
    if original and as_amount(original) is None and digits(original):
        for value in counts:
            if digits(f"{value:.2f}") == digits(original):
                counts[value] += 1
    if not counts:
        return None, 0
    value, n = counts.most_common(1)[0]
    tied = [v for v, k in counts.items() if k == n]
    if n < MIN_VOTES or len(tied) > 1:
        return None, n
    return value, n


def read_cells(
    gray: np.ndarray,
    cells: Sequence[BBox],
    text_height_px: float,
    engine: OcrEngine,
    dpi: int,
    originals: Sequence[str | None],
) -> list[CellReading]:
    """Crop each cell, enlarge it to about CROP_TARGET_PX text height, read it every way in
    READS (one batch per way), and vote."""
    if not cells:
        return []
    h, w = gray.shape
    scale = float(np.clip(CROP_TARGET_PX / max(text_height_px, 1.0), 1.0, 6.0))
    crops = []
    for box in cells:
        x0, x1 = max(0, int(box.x0)), min(w, int(np.ceil(box.x1)))
        y0, y1 = max(0, int(box.y0)), min(h, int(np.ceil(box.y1)))
        crop = gray[y0:y1, x0:x1] if x1 > x0 and y1 > y0 else np.full((8, 8), 255, np.uint8)
        crops.append(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    texts: list[list[str]] = [[] for _ in cells]
    for _, sharpen, charset, threshold in READS:
        images = [_threshold(_sharpen(c) if sharpen else c, threshold) for c in crops]
        batch = engine.recognize_batch(
            images, psm=7, dpi=[round(dpi * scale)] * len(images), charset=charset
        )
        for i, words in enumerate(batch):
            texts[i].append("".join(word.text for word in sorted(words, key=lambda x: x.box.x0)))
    readings = []
    for reads, original in zip(texts, originals, strict=True):
        value, votes = vote(reads, original)
        readings.append(CellReading(tuple(reads), value, votes))
    return readings


def _threshold(image: np.ndarray, mode: str | None) -> np.ndarray:
    if mode is None:
        return image
    if mode == "blur_otsu":
        image = cv2.GaussianBlur(image, (0, 0), 1.2)
    _, binary = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return binary


def _sharpen(image: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(image, (0, 0), 2.0)
    return cv2.addWeighted(image, 2.0, blurred, -1.0, 0)
