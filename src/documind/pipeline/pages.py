"""Every page of a PDF, and where one document ends and the next begins (Stage 6.1,
docs/PHASE6_DESIGN.md).

Each page is first read on its own (text layer or OCR) and extracted on its own, only to get its
**signals**: a title, a document number, a total, a "Page k of n" marker. Then `segment` groups the
pages into documents:

| The page shows | It is |
|---|---|
| "Page k of n" with k > 1 | the same document |
| "Page 1 of n" | a new document |
| a document number different from the current document's | a new document |
| a title and the same number (a header repeated on every page) | the same document |
| a title, no number, after a document with its total | a new document, **uncertain** |
| a title and no number otherwise | the same document, **uncertain** |
| no title, no different number | the same document |

An uncertain boundary is a review reason (`document_boundary_uncertain`), never a silent guess.

A document of several pages is **stacked**: its pages one under the other, as one tall page
(`stack`), at one resolution. Line grouping, extraction, the rules and the review page then work on
it exactly as on a single page.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np

from documind.domain.geometry import BBox
from documind.extraction.extract import Extraction
from documind.extraction.tokens import Token
from documind.ocr.readability import Action, ReadabilityReport

MAX_PAGES = 20  # pages read per file; more: `pages_not_read` (review)
PAGE_MARKER = re.compile(
    r"\b(?:page|seite)\s*(\d{1,3})\s*(?:of|von|sur|/)\s*(\d{1,3})\b", re.IGNORECASE
)


@dataclass(frozen=True)
class PageReading:
    index: int  # 0-based page number in the file
    path: str  # text_layer | scan_ocr
    gray: np.ndarray
    tokens: tuple[Token, ...]  # in this page's pixels
    dpi: float
    readability: ReadabilityReport | None
    check: dict | None  # the text-layer trust check of this page
    extraction: Extraction  # this page alone: only for the boundary signals
    ocr: str | None = None
    art: np.ndarray | None = None  # a text-layer page with its text hidden (pdf.marks)
    annotations: tuple[tuple[str, BBox], ...] = ()  # drawing notes on it: kind and place

    @property
    def number(self) -> str | None:
        return self.extraction.fields["document_number"].value

    @property
    def titled(self) -> bool:
        kind = self.extraction.document_type
        return kind is not None and (
            kind.kind == "other" or any(s.startswith("title:") for s in kind.signals)
        )

    @property
    def has_total(self) -> bool:
        return self.extraction.fields["total"].value is not None

    @property
    def marker(self) -> tuple[int, int] | None:
        text = " ".join(t.text for t in self.tokens)
        m = PAGE_MARKER.search(text)
        return (int(m[1]), int(m[2])) if m else None


@dataclass(frozen=True)
class Group:
    pages: tuple[int, ...]  # indexes into the list of PageReadings
    uncertain: bool = False


def segment(pages: Sequence[PageReading]) -> list[Group]:
    if not pages:
        return []
    groups: list[list[int]] = [[0]]
    uncertain: list[bool] = [False]
    for i in range(1, len(pages)):
        page, current = pages[i], groups[-1]
        number = next((pages[j].number for j in current if pages[j].number), None)
        complete = any(pages[j].has_total for j in current)
        marker = page.marker
        new, unsure = False, False
        if marker is not None and marker[0] > 1:
            new = False
        elif marker is not None and marker[0] == 1:
            new = True
        elif page.number and number and page.number != number:
            new = True
        elif page.titled and page.number and page.number == number:
            new = False
        elif page.titled and not page.number:
            new, unsure = complete, True
        if new:
            groups.append([i])
            uncertain.append(unsure)
        else:
            current.append(i)
            uncertain[-1] = uncertain[-1] or unsure
    return [Group(tuple(g), u) for g, u in zip(groups, uncertain, strict=True)]


@dataclass(frozen=True)
class Stacked:
    gray: np.ndarray
    tokens: tuple[Token, ...]
    dpi: float
    width: int
    height: int


def stack(pages: Sequence[PageReading]) -> Stacked:
    """The pages one under the other, at the lowest DPI among them (a text page is rendered at
    200 DPI, a scanned one at 300), left-aligned on a white background."""
    dpi = min(p.dpi for p in pages)
    images, tokens, offset = [], [], 0.0
    for p in pages:
        scale = dpi / p.dpi
        gray = p.gray
        if scale != 1:
            h, w = gray.shape
            gray = cv2.resize(
                gray, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA
            )
        images.append(gray)
        for t in p.tokens:
            b = t.box
            box = BBox(b.x0 * scale, b.y0 * scale + offset, b.x1 * scale, b.y1 * scale + offset)
            tokens.append(replace(t, id=f"p{p.index}:{t.id}", box=box))
        offset += gray.shape[0]
    width = max(g.shape[1] for g in images)
    canvas = np.full((int(offset), width), 255, np.uint8)
    y = 0
    for g in images:
        canvas[y : y + g.shape[0], : g.shape[1]] = g
        y += g.shape[0]
    return Stacked(canvas, tuple(tokens), dpi, width, int(offset))


def stack_art(pages: Sequence[PageReading], shape: tuple[int, int], dpi: float) -> np.ndarray:
    """The pages' `art`, placed as `stack` places the pages; blank where a page has none."""
    canvas = np.full(shape, 255, np.uint8)
    y = 0
    for p in pages:
        h, w = p.gray.shape
        size = (round(w * dpi / p.dpi), round(h * dpi / p.dpi))
        if p.art is not None:
            art = p.art if size == (w, h) else cv2.resize(p.art, size, interpolation=cv2.INTER_AREA)
            canvas[y : y + size[1], : size[0]] = art
        y += size[1]
    return canvas


def combine_readability(reports: Sequence[ReadabilityReport | None]) -> ReadabilityReport | None:
    """The pages' verdicts as one: the worst action, every reason, the smallest text height."""
    reports = [r for r in reports if r is not None]
    if not reports:
        return None
    severity = [Action.ACCEPT, Action.HUMAN_REVIEW, Action.RETAKE_PHOTO]
    heights = [r.text_height_px for r in reports if r.text_height_px is not None]
    return ReadabilityReport(
        max((r.action for r in reports), key=severity.index),
        tuple(dict.fromkeys(reason for r in reports for reason in r.reasons)),
        min(heights) if heights else None,
        sum(r.numeric_words for r in reports),
        sum(r.uncertain_numeric_words for r in reports),
        tuple(e for r in reports for e in r.uncertain_examples)[:5],
    )
