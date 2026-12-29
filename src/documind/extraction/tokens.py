"""Tokens and lines: the one input shape field extraction reads, whatever produced the text.

A token is a word with its box (page pixels) and its OCR **agreement**: how consistently the
OCR views read it (1.0 for a PDF text layer, which is exact). Agreement measures OCR certainty,
not whether the token is the right value for a field (proposal E.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from documind.domain.geometry import BBox
from documind.ocr.consensus import ConsensusWord
from documind.pdf.text_layer import TextWord


@dataclass(frozen=True, slots=True)
class Token:
    id: str
    text: str
    box: BBox  # page pixels
    agreement: float  # 0..1; 1.0 for a text layer
    method: str  # how the word was read: consensus method, "recovered" or "text_layer"
    readings: tuple[str, ...] = ()  # the OCR engines' distinct readings, best first
    seen_agreement: float = 1.0  # agreement among the views that read it (ADR-0059)
    engine: str = ""  # the other OCR engine: agree | disagree | missed | "" (ADR-0062)


@dataclass(frozen=True)
class Line:
    index: int
    tokens: tuple[Token, ...]  # left to right

    @property
    def box(self) -> BBox:
        return BBox.union_all([t.box for t in self.tokens])

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens)


def tokens_from_consensus(words: Sequence[ConsensusWord]) -> list[Token]:
    return [
        Token(
            f"t{i}",
            w.text,
            w.box,
            w.agreement,
            w.method,
            tuple(r.text for r in w.readings),
            w.seen_agreement,
            w.engine,
        )  # fmt: skip
        for i, w in enumerate(words)
    ]


def tokens_from_text_layer(words: Sequence[TextWord], width: float, height: float) -> list[Token]:
    return [
        Token(f"t{i}", w.text, w.box.scaled(width, height), 1.0, "text_layer")
        for i, w in enumerate(words)
    ]


TALL = 2.0  # a token this many times the page's median height is "tall"


def group_lines(tokens: Sequence[Token]) -> list[Line]:
    """Group tokens into text lines, top to bottom.

    A token joins the current line when it overlaps the line's band vertically by at least half
    of the smaller height. The band is the *median* top and bottom of the line's tokens, so one
    odd token cannot stretch it. A **tall** token (more than TALL x the median token height: a
    smudge, a rule, merged characters) never starts or widens a line; it joins the line it
    overlaps most. Without this, one seven-row-tall misread glued three item rows together
    (E19, invoice 102).
    """
    if not tokens:
        return []
    median_height = float(np.median([t.box.height for t in tokens]))
    # A speck: letters or digits on a box far too short to be text ("ee", "cme", 2 px tall on
    # 20 px text). Specks pulled line bands off and became a row's last token, so a correctly
    # read amount was not taken (E19 photos C_faded_shadow 302, C_folded 306). Punctuation-only
    # tokens (".", "-") are kept: they are short by nature.
    tokens = [t for t in tokens if not _speck(t, median_height)]
    if not tokens:
        return []
    # A page that is slightly rotated puts the words of one row at different heights, and far
    # apart (a description and its amount) they no longer overlap. Grouping uses boxes
    # straightened by the measured skew; the tokens keep their real boxes.
    slope_at = _skew(tokens, median_height)
    box = {id(t): _straightened(t.box, slope_at(t.box.center[1])) for t in tokens}
    is_tall = [t.box.height > TALL * median_height for t in tokens]
    lines: list[list[Token]] = []
    regular = (t for t, tall in zip(tokens, is_tall, strict=True) if not tall)
    for token in sorted(regular, key=lambda t: box[id(t)].center[1]):
        if lines and box[id(token)].vertical_overlap(_band(lines[-1], box)) >= 0.5:
            lines[-1].append(token)
        else:
            lines.append([token])
    for token in (t for t, tall in zip(tokens, is_tall, strict=True) if tall):
        overlaps = [_overlap_px(box[id(token)], _band(group, box)) for group in lines]
        if overlaps and max(overlaps) > 0:
            lines[overlaps.index(max(overlaps))].append(token)
        else:
            lines.append([token])
    lines.sort(key=lambda group: _band(group, box).center[1])
    return [Line(i, tuple(sorted(group, key=lambda t: t.box.x0))) for i, group in enumerate(lines)]


SPECK = 0.35  # letters or digits on a box shorter than this x the median height are noise
MIN_SKEW = 0.004  # slopes below this (0.23 degrees) are left alone
MIN_SKEW_PAIRS = 8
LOCAL_SKEW_REACH = 15.0  # text heights above and below a row whose word pairs set its slope
MIN_LOCAL_PAIRS = 5


def _speck(token: Token, median_height: float) -> bool:
    return any(ch.isalnum() for ch in token.text) and token.box.height < SPECK * median_height


def _skew(tokens: Sequence[Token], median_height: float):
    """The text slope (dy/dx) as a function of height on the page.

    Measured on neighbouring words of one line: each word and the nearest word to its right
    that overlaps it vertically, is of similar height and is within three text heights. When
    the page as a whole is not skewed (median slope under MIN_SKEW, or too few pairs), the slope
    is 0 everywhere: pair slopes on a level page are just noise. Otherwise the slope at a height
    is the median of the pairs near it: a photo flattened from a wrong outline is *fanned*
    (E19, photo E_two_receipts 304: -0.064 at the top, -0.007 at the bottom), and one global
    slope fixed its date but broke its subtotal."""
    ordered = sorted(tokens, key=lambda t: t.box.x0)
    pairs = []  # (height on the page, slope)
    for k, a in enumerate(ordered):
        for b in ordered[k + 1 :]:
            gap = b.box.x0 - a.box.x1
            if gap > 3 * median_height:
                break
            ratio = b.box.height / a.box.height if a.box.height else 0
            if gap >= 0 and 0.6 <= ratio <= 1.6 and a.box.vertical_overlap(b.box) >= 0.5:
                dx = b.box.center[0] - a.box.center[0]
                if dx > 0:
                    pairs.append((a.box.center[1], (b.box.center[1] - a.box.center[1]) / dx))
                break
    if len(pairs) < MIN_SKEW_PAIRS:
        return lambda y: 0.0
    overall = float(np.median([s for _, s in pairs]))
    if abs(overall) < MIN_SKEW:
        return lambda y: 0.0
    reach = LOCAL_SKEW_REACH * median_height

    def slope_at(y: float) -> float:
        near = [s for py, s in pairs if abs(py - y) <= reach]
        return float(np.median(near)) if len(near) >= MIN_LOCAL_PAIRS else overall

    return slope_at


def _straightened(b: BBox, slope: float) -> BBox:
    """The box moved up or down by the skew at its centre, so one row lines up."""
    if slope == 0.0:
        return b
    dy = slope * b.center[0]
    return BBox(b.x0, b.y0 - dy, b.x1, b.y1 - dy)


def _band(group: Sequence[Token], box: dict[int, BBox]) -> BBox:
    """The line's vertical band: median top and bottom, full width."""
    return BBox(
        min(box[id(t)].x0 for t in group),
        float(np.median([box[id(t)].y0 for t in group])),
        max(box[id(t)].x1 for t in group),
        float(np.median([box[id(t)].y1 for t in group])),
    )


def _overlap_px(a: BBox, b: BBox) -> float:
    return max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
