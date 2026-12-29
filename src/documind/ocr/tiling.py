"""Read a tall page (a long receipt) in overlapping horizontal bands, then merge.

Why tile at all: a long receipt photographed from a distance has small text, so its views are
enlarged 3-4x. Enlarging a whole long page that much makes a very large image (memory, OCR
time). Bands keep each OCR call under a pixel budget. They add no detail: the photo's own
resolution still sets the limit (docs/EDGE_CASES.md).

The three long-receipt edge cases this module must get right:

1. **Overlap duplication.** A line in the overlap is read by both bands. Duplicates are
   removed by *position*: two readings are the same word only if their boxes cover the same
   place on the page, never because their text is equal.
2. **Repeated products.** Two identical rows ("Milk 1L 1.23" twice) are at different heights,
   so they never overlap and both are kept. De-duplicating by text alone would lose a real
   purchase.
3. **Reading order.** Every word is mapped into page coordinates before merging, so the order
   comes from where words are on the page, not from which band was processed first.

A band boundary can cut a line in half. Words touching an inner boundary are dropped; the
overlap (at least 3 text heights) guarantees the neighbouring band saw that line whole.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from documind.ocr.base import OcrWord


@dataclass(frozen=True, slots=True)
class Band:
    y0: int  # top row in page pixels (inclusive)
    y1: int  # bottom edge in page pixels (exclusive)


def plan_bands(
    height: int, width: int, upscale: float, max_pixels: int, text_height_px: float | None
) -> list[Band]:
    """Split [0, height) into overlapping bands whose enlarged views stay under max_pixels."""
    if height * width * upscale**2 <= max_pixels:
        return [Band(0, height)]
    text = text_height_px or 20.0
    overlap = int(max(3 * text, 32))
    band = int(max_pixels / (width * upscale**2))
    band = max(band, 4 * overlap)  # a band must be much taller than the overlap to make progress
    bands, y = [], 0
    while True:
        end = min(y + band, height)
        bands.append(Band(y, end))
        if end == height:
            return bands
        y = end - overlap


def merge_bands(
    reads: Sequence[tuple[Band, Sequence[OcrWord]]], page_height: int, text_height_px: float | None
) -> list[OcrWord]:
    """Merge per-band words (already in page coordinates) into one list for the page."""
    margin = 0.25 * (text_height_px or 20.0) + 2
    kept: list[tuple[float, Band, OcrWord]] = []  # (distance to the band's cut edges, band, word)
    for band, words in reads:
        for word in words:
            touches_top = band.y0 > 0 and word.box.y0 < band.y0 + margin
            touches_bottom = band.y1 < page_height and word.box.y1 > band.y1 - margin
            if touches_top or touches_bottom:
                continue  # cut by the boundary; the neighbouring band has it whole
            inner_top = word.box.y0 - band.y0 if band.y0 > 0 else float("inf")
            inner_bottom = band.y1 - word.box.y1 if band.y1 < page_height else float("inf")
            kept.append((min(inner_top, inner_bottom), band, word))

    # Most interior first: when two bands read the same place, keep the reading farther from
    # its band's cut edges (more surrounding context for the engine's line finding).
    kept.sort(key=lambda item: -item[0])
    result: list[tuple[Band, OcrWord]] = []
    for _, band, word in kept:
        duplicate = any(
            other_band != band
            and word.box.vertical_overlap(other.box) >= 0.5
            and word.box.horizontal_overlap(other.box) >= 0.5
            for other_band, other in result
        )
        if not duplicate:
            result.append((band, word))
    return sorted((w for _, w in result), key=lambda w: (w.box.y0, w.box.x0))
