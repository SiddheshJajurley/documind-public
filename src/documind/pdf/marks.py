"""Marks made on a PDF after it was printed: a pen, a tablet, a PDF reader's drawing tools
(ADR-0080). The text layer does not know about them, so "9,925.19" crossed out with "450.00"
written below was accepted at 9,925.19.

`text_layer.open_page` renders the page a second time with its text hidden (`art`). What is left
is what the text layer cannot explain: rules, table borders, shading, logos, images, pen strokes.
Two questions about it, for each value the document would be accepted with:

1. **Is something drawn through the value?** (`crossed`) Ink over the middle of a word. A table
   border runs along a cell's edge and an underline below it, so only the middle band counts.
2. **Is something drawn beside it?** (`beside`) Strokes within a few text heights of an amount or
   a date, that are not straight rules or solid fills.

Drawing notes of a PDF reader (`ANNOTATIONS`) count wherever they are on the page.

A page that is itself an image (a searchable scan) has all its print in `art`: there, only ink
that the text layer has no word for is judged, and a line through a value is found by
`trust.cross_check`, which reads the value from the pixels.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import BBox

# PDF annotation subtypes people draw or write with (never links, form fields or pop-ups).
ANNOTATIONS = {3: "free_text", 11: "squiggly", 12: "strike_out", 14: "caret", 15: "ink"}
ZONE_FIELDS = ("subtotal", "tax", "total", "amount_paid", "date", "due_date")
INK = 60  # gray levels darker than the paper around it
MIDDLE = 0.25  # of a word's height cut from the top and the bottom: the middle band
CROSSED = 0.5  # of the band's columns with ink: something runs through the word
ZONE_X, ZONE_Y = 3.0, 2.2  # how far "beside" reaches, in text heights
MIN_STROKE = 0.5  # of the text height: smaller specks are not writing
SOLID = 0.6  # of the text height: ink this thick both ways is a fill, not a pen (crossing strokes)
FILLED = 0.97  # of a word's box: more ink than this is a coloured cell; a scribble leaves gaps
THIN = 0.12  # of the text height: a straight piece this thin is the side of a small box
IMAGE_PAGE = 0.5  # of the words standing on `art` ink: the page is an image of itself


def ink(art: np.ndarray) -> np.ndarray:
    """Dark pixels, against the page's own paper colour."""
    paper = float(np.percentile(art, 90))
    return (art.astype(np.float32) < paper - INK).astype(np.uint8)


def strokes(dark: np.ndarray, height: float) -> np.ndarray:
    """The ink without straight horizontal and vertical rules and without solid fills."""
    long, solid = max(9, int(3 * height)), max(5, int(SOLID * height))
    out = dark.copy()
    for shape in ((long, 1), (1, long), (solid, solid)):
        kernel = np.ones(shape[::-1], np.uint8)
        found = cv2.morphologyEx(dark, cv2.MORPH_OPEN, kernel)
        out[cv2.dilate(found, np.ones((3, 3), np.uint8)) > 0] = 0
    return out


def _cut(a: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    h, w = a.shape
    return a[max(0, int(y0)) : min(h, int(np.ceil(y1))), max(0, int(x0)) : min(w, int(np.ceil(x1)))]


def crossed(dark: np.ndarray, box: BBox) -> bool:
    height = box.y1 - box.y0
    band = _cut(dark, box.x0, box.y0 + MIDDLE * height, box.x1, box.y1 - MIDDLE * height)
    if not band.size or float(band.any(axis=0).mean()) < CROSSED:
        return False
    return float(_cut(dark, box.x0, box.y0, box.x1, box.y1).mean()) < FILLED


def _zone(box: BBox) -> BBox:
    height = box.y1 - box.y0
    x, y = ZONE_X * height, ZONE_Y * height
    return BBox(max(0, box.x0 - x), max(0, box.y0 - y), box.x1 + x, box.y1 + y)


def _written(pen: np.ndarray, box: BBox) -> np.ndarray | None:
    """The strokes beside a value, as a mask over its zone; None when there is no writing."""
    height = box.y1 - box.y0
    z = _zone(box)
    zone = _cut(pen, z.x0, z.y0, z.x1, z.y1)
    if not zone.any():
        return None
    _, labels, stats, _ = cv2.connectedComponentsWithStats(np.ascontiguousarray(zone))
    writing = (stats[:, cv2.CC_STAT_HEIGHT] >= MIN_STROKE * height) & (
        stats[:, cv2.CC_STAT_WIDTH] > max(3, THIN * height)
    )
    writing[0] = False  # the background
    return writing[labels] if writing.any() else None


def beside(pen: np.ndarray, box: BBox) -> bool:
    return _written(pen, box) is not None


@dataclass(frozen=True)
class Mark:
    """One thing drawn on the page, for the reviewer: `fields` are the values it casts doubt on."""

    kind: str  # "crossed" | "beside" | a drawing note (ANNOTATIONS)
    box: BBox
    fields: tuple[str, ...] = ()


def _layers(art: np.ndarray, words: Sequence[BBox]) -> tuple[np.ndarray, np.ndarray, float, bool]:
    """All ink, the pen-like part of it, the text height, and whether the page is an image."""
    dark = ink(art)
    height = float(np.median([b.y1 - b.y0 for b in words]))
    areas = [a for b in words if (a := _cut(dark, b.x0, b.y0, b.x1, b.y1)).size]
    printed = np.mean([a.mean() > 0.05 for a in areas]) if areas else 0.0
    image_page = bool(printed >= IMAGE_PAGE)
    pen = strokes(dark, height)
    if image_page:
        for b in words:
            pad = 0.35 * (b.y1 - b.y0)
            _cut(pen, b.x0 - pad, b.y0 - pad, b.x1 + pad, b.y1 + pad)[:] = 0
    return dark, pen, height, image_page


def marked(
    art: np.ndarray | None, words: Sequence[BBox], values: Iterable[tuple[str, BBox]]
) -> dict[str, str]:
    """{field: "crossed" | "beside"} for the values something was drawn on. `words`: every word of
    the text layer, `values`: (field, word box) of each value, all in pixels of `art`."""
    if art is None or not words:
        return {}
    dark, pen, _, image_page = _layers(art, words)
    if not dark.any():
        return {}
    found: dict[str, str] = {}
    for name, box in values:
        if not image_page and crossed(dark, box):
            found[name] = "crossed"
        elif name in ZONE_FIELDS and name not in found and beside(pen, box):
            found[name] = "beside"
    return found


def locate(
    art: np.ndarray,
    words: Sequence[BBox],
    values: Sequence[tuple[str, BBox]],
    found: dict[str, str],
) -> list[Mark]:
    """Where the marks behind `marked`'s answer are, to show them. It decides nothing."""
    _, pen, height, _ = _layers(art, words)
    zones = [(n, b) for n, b in values if n in found and n in ZONE_FIELDS]
    marks = []
    for name, kind in found.items():
        if kind != "crossed":
            continue
        own = [b for n, b in values if n == name]
        pad = 0.3 * height
        box = BBox(max(0, min(b.x0 for b in own) - pad), max(0, min(b.y0 for b in own) - pad),
                   max(b.x1 for b in own) + pad, max(b.y1 for b in own) + pad)  # fmt: skip
        # A neighbour flagged only because this stroke is near it is shown here too.
        near = [n for n, b in zones if n != name and _touch(_zone(b), box)]
        marks.append(Mark("crossed", box, tuple(dict.fromkeys([name, *near]))))
        _cut(pen, box.x0 - pad, box.y0 - pad, box.x1 + pad, box.y1 + pad)[:] = 0
    # Strokes standing close together are one piece of writing ("450.00").
    size = max(3, int(0.9 * height))
    _, blobs = cv2.connectedComponents(cv2.dilate(pen, np.ones((size, size), np.uint8)))
    owners: dict[int, list[str]] = {}
    for name, box in zones:
        writing = _written(pen, box)
        if writing is not None:
            z = _zone(box)
            for blob in np.unique(_cut(blobs, z.x0, z.y0, z.x1, z.y1)[writing]):
                owners.setdefault(int(blob), []).append(name)
    for blob, names in owners.items():
        y, x = np.nonzero((blobs == blob) & (pen > 0))
        box = BBox(float(x.min()), float(y.min()), float(x.max() + 1), float(y.max() + 1))
        marks.append(Mark("beside", box, tuple(dict.fromkeys(names))))
    return marks


def _touch(a: BBox, b: BBox) -> bool:
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1
