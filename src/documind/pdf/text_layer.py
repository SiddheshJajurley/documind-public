"""Read a digital PDF's text layer as words with boxes, and render pages to images.

PDFium gives one box per character, in PDF points with the origin at the *bottom*-left.
We group characters into words and convert to the IR convention: normalized to the page,
origin top-left. Forgetting the y-flip is the classic bug; docs/ENVIRONMENT.md shows a check
that catches it (0 of 53 boxes land on ink when the flip is missing).

**PDFium is not thread-safe.** Measured here: 4 threads rendering PDFs at the same time
crashed the whole process (exit code 3, no Python error); with a lock, the same work
finished. Every PDFium call must hold `PDFIUM_LOCK`. Use `read_pdf_page`, which opens,
renders, extracts and closes the document inside the lock, from any thread. (Closing inside
the lock matters: a document freed later by the garbage collector, from another thread, would
call PDFium unlocked.)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from documind.domain.geometry import BBox
from documind.pdf.marks import ANNOTATIONS

PDFIUM_LOCK = threading.RLock()

# PDFium's built-in standard fonts, never the host's (sprint 1, S2; ADR-0071). A PDF that uses an
# unembedded standard font (Helvetica, Times-Roman, Courier) was drawn with the host's fonts on
# Windows (Arial, Times New Roman) and with PDFium's own on Linux, so one page gave two images:
# OCR read the synthetic invoice at 98.1% on Windows and 94.3% in the production container, and
# CI disagreed with local runs. Without a system font lookup every platform renders as
# production (Linux) already did. Every process that renders imports this module, the parser
# sandbox's child included.
pdfium_raw.FPDF_SetSystemFontInfo(None)


@dataclass(frozen=True, slots=True)
class TextWord:
    text: str
    box: BBox  # normalized to the page: 0..1 on both axes, origin top-left


class UnsupportedPageError(ValueError):
    """The page uses a feature this module does not handle yet; never guess silently."""


class PageTooLarge(ValueError):
    """The page is so large that even at MIN_RENDER_DPI it would not fit MAX_RENDER_PIXELS."""


# The size guard (docs/SANDBOX_DESIGN.md): a 637-byte PDF can declare a 200-inch page, and
# rendering it at 200 DPI took 1.9 GB at 6000 pt and was killed at 14400 pt. The DPI is lowered
# so the page fits; an A4 page at 300 DPI (8.7 MP) is never affected.
MAX_RENDER_PIXELS = 40_000_000  # the same limit as photos (ingestion.images.MAX_PIXELS)
MAX_RENDER_SIDE = 20_000  # pixels: also stops a 1 x 50000 pt sliver
MAX_FORM_DEPTH = 8  # form XObjects inside each other
MIN_RENDER_DPI = 72.0  # below this, text is unreadable anyway: reject


def render_dpi(width_pt: float, height_pt: float, dpi: float) -> float:
    """The DPI to render a page of this size at: `dpi`, or less if the page would be too big."""
    width_in, height_in = max(width_pt, 1e-6) / 72, max(height_pt, 1e-6) / 72
    fit = min(
        dpi,
        (MAX_RENDER_PIXELS / (width_in * height_in)) ** 0.5,
        MAX_RENDER_SIDE / max(width_in, height_in),
    )
    if fit < MIN_RENDER_DPI:
        raise PageTooLarge(
            f"page is {width_pt:g} x {height_pt:g} pt: under {MIN_RENDER_DPI:g} DPI to fit "
            f"{MAX_RENDER_PIXELS:,} pixels"
        )
    return fit


@dataclass(frozen=True)
class RenderedPage:
    pages: int  # pages in the document
    gray: np.ndarray
    words: list[TextWord]
    dpi: float  # the DPI actually used (lower than asked for an oversized page)
    art: np.ndarray | None = None  # the page with its text hidden; None: nothing but text
    # Drawing notes on the page (pdf.marks.ANNOTATIONS): kind and box, in fractions of the page.
    annotations: tuple[tuple[str, BBox], ...] = ()


def open_page(pdf: bytes | str | Path, index: int, dpi: float) -> RenderedPage:
    """Count the pages, render one (within the size guard) and extract its words. Safe to call
    from several threads."""
    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(pdf)
        try:
            pages = len(document)
            page = document[index]
            try:
                used = render_dpi(*page.get_size(), dpi)
                gray, words = render_gray(page, used), extract_words(page)
                notes = _drawing_notes(page)
                return RenderedPage(pages, gray, words, used, _render_art(page, used), notes)
            finally:
                page.close()
        finally:
            document.close()


def read_pdf_page(
    pdf: bytes | str | Path, index: int, dpi: float
) -> tuple[np.ndarray, list[TextWord]]:
    """Render one page (within the size guard) and extract its words."""
    page = open_page(pdf, index, dpi)
    return page.gray, page.words


def _drawing_notes(page: pdfium.PdfPage) -> tuple[tuple[str, BBox], ...]:
    width, height = page.get_size()
    found = []
    for i in range(pdfium_raw.FPDFPage_GetAnnotCount(page)):
        note = pdfium_raw.FPDFPage_GetAnnot(page, i)
        if note:
            kind = ANNOTATIONS.get(pdfium_raw.FPDFAnnot_GetSubtype(note))
            r = pdfium_raw.FS_RECTF()
            placed = pdfium_raw.FPDFAnnot_GetRect(note, r)
            pdfium_raw.FPDFPage_CloseAnnot(note)
            if kind is None:
                continue
            xs, ys = sorted((r.left / width, r.right / width)), sorted((r.bottom, r.top))
            # A note without a usable place still counts: it is shown on the whole page.
            box = BBox(0.0, 0.0, 1.0, 1.0)
            if placed:
                x0, x1 = (min(1.0, max(0.0, x)) for x in xs)
                y1, y0 = (min(1.0, max(0.0, 1 - y / height)) for y in ys)
                box = BBox(x0, y0, x1, y1) if x1 > x0 and y1 > y0 else box
            found.append((kind, box))
    return tuple(found)


def _render_art(page: pdfium.PdfPage, dpi: float) -> np.ndarray | None:
    """The page with its text made invisible (pdf.marks). Call it last: it changes the open page,
    never the file. None when the page holds nothing but text."""
    objects = list(page.get_objects(max_depth=MAX_FORM_DEPTH))
    text = [o for o in objects if o.type == pdfium_raw.FPDF_PAGEOBJ_TEXT]
    forms = sum(o.type == pdfium_raw.FPDF_PAGEOBJ_FORM for o in objects)
    if len(text) + forms == len(objects) and not pdfium_raw.FPDFPage_GetAnnotCount(page):
        return None
    for o in text:
        pdfium_raw.FPDFTextObj_SetTextRenderMode(o, pdfium_raw.FPDF_TEXTRENDERMODE_INVISIBLE)
    return render_gray(page, dpi)


def extract_words(page: pdfium.PdfPage) -> list[TextWord]:
    """Group the page's characters into whitespace-separated words, in content order."""
    with PDFIUM_LOCK:
        return _extract_words(page)


def _extract_words(page: pdfium.PdfPage) -> list[TextWord]:
    if page.get_rotation() != 0:
        # /Rotate changes how character boxes relate to the rendered image. Until that
        # mapping is implemented and tested, refuse instead of returning misplaced boxes.
        raise UnsupportedPageError(f"page rotation {page.get_rotation()} is not supported yet")

    width, height = page.get_size()
    textpage = page.get_textpage()
    words: list[list] = []  # [text, left, bottom, right, top] in PDF points
    current: list | None = None
    count = textpage.count_chars()
    for i in range(count):
        char = textpage.get_text_range(i, 1)
        if not char or char.isspace():
            current = None
            continue
        left, bottom, right, top = textpage.get_charbox(i)
        if current is not None and not _continues_word(current, left, bottom, top):
            # "_" is drawn below the letters, so its box fails the same-line test: inside a word
            # ("invoice_number_1") it is judged by the horizontal gap alone. A run of them, a
            # blank to fill in ("Total____5.00"), still ends the word.
            inside = (
                char == "_"
                and current[0][-1].isalnum()
                and i + 1 < count
                and textpage.get_text_range(i + 1, 1).isalnum()
                and _close(current, left, top - bottom)
            )
            if not inside:
                current = None
        if current is None:
            current = [char, left, bottom, right, top]
            words.append(current)
            continue
        current[0] += char
        current[1:] = [
            min(current[1], left),
            min(current[2], bottom),
            max(current[3], right),
            max(current[4], top),
        ]

    return [
        TextWord(
            text,
            BBox(left / width, (height - top) / height, right / width, (height - bottom) / height),
        )
        for text, left, bottom, right, top in words
    ]


def _continues_word(word: list, left: float, bottom: float, top: float) -> bool:
    """A character continues the current word if it sits on the same line, close to it.

    Word breaks come mainly from space characters, including the ones PDFium infers from
    layout. The gap rule is only a safety net for separate text runs on one line (table
    columns), so it must be generous: in a fixed-pitch font like Courier, glyph boxes inside
    one word are up to half a character height apart (measured: 3.0 pt at 9 pt, between "." and
    "0"). A rule of half a character height split "336.05" into "336." and "05".
    """
    _, _, w_bottom, _, w_top = word
    line_height = max(top - bottom, w_top - w_bottom, 1e-6)
    same_line = abs((bottom + top) / 2 - (w_bottom + w_top) / 2) < 0.6 * line_height
    return same_line and _close(word, left, top - bottom)


def _close(word: list, left: float, height: float) -> bool:
    """The next character starts within one line height of the word's right edge."""
    _, _, w_bottom, w_right, w_top = word
    return left - w_right <= max(height, w_top - w_bottom, 1e-6)


def render_gray(page: pdfium.PdfPage, dpi: float) -> np.ndarray:
    """Render a page to an 8-bit grayscale array of shape (height, width)."""
    with PDFIUM_LOCK:
        image = page.render(scale=dpi / 72).to_pil().convert("L")
    return np.asarray(image, dtype=np.uint8)
