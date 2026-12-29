"""Process one file end to end: check it, choose the path, extract, and return the JSON-ready
result. Used by `python -m documind process` and by the evaluation harness, so both run exactly
the same code. Design: docs/PHASE1_COMPLETION_DESIGN.md, section 2.

| Input                         | Path                                                        |
|-------------------------------|-------------------------------------------------------------|
| PDF with a text layer         | text layer (exact, no OCR)                                  |
| PDF without one (a scan)      | render at 300 DPI -> multi-view OCR -> readability verdict  |
| JPEG / PNG                    | photo pipeline: find the paper, flatten, OCR, verdict, re-read |

Only the first page is read in version 1; the number of ignored pages is reported.
"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from documind.domain.geometry import BBox
from documind.extraction.extract import (
    Extraction,
    ExtractionSettings,
    extract_fields,
    with_review,
)
from documind.extraction.tokens import Token, tokens_from_consensus, tokens_from_text_layer
from documind.ingestion.images import sniff_format
from documind.ocr.base import OcrEngine, OcrEngineError
from documind.ocr.multiview import read_page
from documind.ocr.readability import ReadabilityReport, assess_readability
from documind.ocr.setup import (  # noqa: F401 - scripts import ocr_setup_id from here
    DEFAULT_OCR,
    DEFAULT_VOTER_WEIGHT,
    OCR_SETUPS,
    ocr_setup_id,
)
from documind.pdf import marks, trust
from documind.pipeline.extract import OcrSetup, extract_from_photo
from documind.pipeline.pages import (
    MAX_PAGES,
    Group,
    PageReading,
    combine_readability,
    segment,
    stack,
    stack_art,
)
from documind.sandbox import InProcess, ParseRejected, Sandbox

PDF_TEXT_DPI = 200  # boxes only: the text layer itself is exact
SCAN_DPI = 300
MIN_TEXT_WORDS = 3  # fewer words than this: the PDF is treated as a scan


class InputRejected(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class EngineUnavailable(RuntimeError):
    """OCR is needed, and no engine (native Tesseract or the Docker image) was found."""


class LazyEngine:
    """Starts the OCR setup only when a file needs OCR, once, even when several threads ask at
    the same time. Close it at the end. The setup comes from `setup` or DOCUMIND_OCR:
    "tesseract+rapid" (default), "tesseract" or "rapid" (docs/SECOND_OCR_ENGINE_DESIGN.md)."""

    def __init__(self, setup: str | None = None) -> None:
        self.choice = setup or os.environ.get("DOCUMIND_OCR", DEFAULT_OCR)
        if self.choice not in OCR_SETUPS:
            raise ValueError(f"DOCUMIND_OCR must be one of {OCR_SETUPS}, not {self.choice}")
        self.engine: OcrSetup | None = None
        self.tried = False
        self._lock = threading.Lock()

    def __call__(self) -> OcrSetup | None:
        with self._lock:
            if not self.tried:
                self.tried = True
                self.engine = _build_setup(self.choice)
            return self.engine

    def close(self) -> None:
        if self.engine is not None:
            self.engine.close()


def _build_setup(choice: str) -> OcrSetup | None:
    from documind.imaging.views import BASE

    rapid = None
    if "rapid" in choice:
        from documind.ocr.rapid import RapidOcrEngine

        try:
            rapid = RapidOcrEngine()
        except OcrEngineError:
            if choice == "rapid":
                raise
            logging.getLogger(__name__).warning(
                "RapidOCR is not installed: reading with Tesseract alone"
            )
    if choice == "rapid":
        return OcrSetup(rapid, views=(BASE,))  # one reading per page; rapid also re-reads
    from documind.ocr.tesseract import TesseractEngine

    tesseract = TesseractEngine.autodetect(persistent=True, threads=2)
    if tesseract is None:
        return None
    weight = float(os.environ.get("DOCUMIND_OCR_VOTER_WEIGHT", DEFAULT_VOTER_WEIGHT))
    return OcrSetup(tesseract, voters=(rapid,) if rapid else (), voter_weight=weight)


@dataclass(frozen=True)
class ProcessResult:
    extraction: Extraction
    path: str  # text_layer | scan_ocr | photo
    pages: int
    readability: ReadabilityReport | None
    sha256: str
    # The page the boxes are measured on (flattened photo, scan render or PDF render), and
    # every word read on it: for the review page (docs/REVIEW_PAGE_DESIGN.md).
    page_image: np.ndarray | None = field(default=None, repr=False, compare=False)
    tokens: tuple[Token, ...] = field(default=(), repr=False, compare=False)
    ocr: str | None = (
        None  # which OCR read it ("tesseract+rapidocr", weight), None for a text layer
    )
    text_layer_check: dict | None = None  # PDFs: what the text-layer trust check found
    # Stage 6.1: the pages (1-based) this result covers, and its place among the documents found
    # in the file (part 0 of 1 for a single document).
    page_from: int = 1
    page_to: int = 1
    part: int = 0
    parts: int = 1

    def page_png(self) -> bytes | None:
        if self.page_image is None:
            return None
        ok, encoded = cv2.imencode(".png", self.page_image)
        return encoded.tobytes() if ok else None

    def to_dict(self, name: str | None = None) -> dict:
        out = self.extraction.to_dict()
        out["source"] = {
            "file": name,
            "sha256": self.sha256,
            "path": self.path,
            "pages": self.pages,
            "pages_ignored": max(0, self.pages - MAX_PAGES),
            "page_from": self.page_from,
            "page_to": self.page_to,
            "part": self.part,
            "parts": self.parts,
            "ocr": self.ocr,
            "text_layer_check": self.text_layer_check,
        }
        if self.readability is not None:
            r = self.readability
            out["readability"] = {
                "action": r.action.value,
                "reasons": list(r.reasons),
                "text_height_px": r.text_height_px,
                "uncertain_examples": list(r.uncertain_examples),
            }
        w, h = self.extraction.page_size
        out["words"] = [
            {
                "text": t.text,
                "bbox": _normalized(t.box, w, h),
                "ocr_agreement": round(t.agreement, 3),
                "read_by": t.method,
            }
            for t in self.tokens
        ]
        return out


def process_bytes(
    data: bytes,
    settings: ExtractionSettings | None = None,
    engine: Callable[[], OcrEngine | None] | OcrEngine | None = None,
    reread: bool = True,
    verify_text_layer: bool = True,
    sandbox: Sandbox | InProcess | None = None,
) -> ProcessResult:
    """The first document of the file. If the file holds more (Stage 6.1), the result says so and
    goes to review (`more_documents_in_file`): use `process_all` to get every one."""
    results = process_all(data, settings, engine, reread, verify_text_layer, sandbox)
    if len(results) == 1:
        return results[0]
    first = results[0]
    reviewed = with_review(first.extraction, {}, ("more_documents_in_file",))
    return dataclasses.replace(first, extraction=reviewed)


def process_all(
    data: bytes,
    settings: ExtractionSettings | None = None,
    engine: Callable[[], OcrEngine | None] | OcrEngine | None = None,
    reread: bool = True,
    verify_text_layer: bool = True,
    sandbox: Sandbox | InProcess | None = None,
) -> list[ProcessResult]:
    """Every document in the file, in page order: one for a photo, one per document found in a
    PDF (docs/PHASE6_DESIGN.md, stage 6.1).
    `engine`: an engine, or a factory called only when OCR is needed.
    `sandbox`: where the file's bytes are parsed (PDFium, Pillow); the worker, the CLI and the
    evaluation pass a `Sandbox` (a child process with limits), the default parses here
    (docs/SANDBOX_DESIGN.md).
    `verify_text_layer`: check a PDF's text layer against the rendered page before trusting it
    (docs/TEXT_LAYER_TRUST_DESIGN.md); off only to measure the system without the check (E26)."""
    if not data:
        raise InputRejected("empty_file", "the file is empty")
    digest = hashlib.sha256(data).hexdigest()
    parser = sandbox or InProcess()
    if data.startswith(b"%PDF"):
        return _pdf(data, digest, settings, engine, verify_text_layer, parser)
    if sniff_format(data) is None:
        raise InputRejected("unsupported_format", "not a PDF, JPEG or PNG")
    try:
        image = parser.image(data)
    except ParseRejected as e:
        raise InputRejected(e.code, str(e)) from e
    setup = _engine(engine)
    result, x = extract_from_photo(image, setup, settings, reread)
    tokens = tuple(tokens_from_consensus(result.page.words))
    image = result.rectified.image
    return [
        ProcessResult(
            x,
            "scan_ocr" if result.scanned else "photo",  # an image of a scanned page (ADR-0046)
            1,
            result.readability,
            digest,
            image,
            tokens,
            _ocr_name(setup),
        )
    ]


def process_file(path: str | Path, **kwargs) -> ProcessResult:
    path = Path(path)
    if not path.is_file():
        raise InputRejected("not_found", f"no such file: {path}")
    return process_bytes(path.read_bytes(), **kwargs)


def _pdf(
    data: bytes, digest: str, settings, engine, verify: bool, parser: Sandbox | InProcess
) -> list[ProcessResult]:
    try:
        first = parser.pdf(data, PDF_TEXT_DPI, 0)
    except ParseRejected as e:
        raise InputRejected(e.code, str(e)) from e
    total = first.pages
    readings = [
        _read_page(data, i, first if i == 0 else None, settings, engine, verify, parser)
        for i in range(min(total, MAX_PAGES))
    ]
    groups = segment(readings)
    return [
        _document(readings, group, k, len(groups), total, digest, settings, engine)
        for k, group in enumerate(groups)
    ]


def _read_page(data, index, rendered, settings, engine, verify, parser) -> PageReading:
    """One page on its own: its text layer (checked), or OCR."""
    try:
        rendered = rendered or parser.pdf(data, PDF_TEXT_DPI, index)
    except ParseRejected as e:
        raise InputRejected(e.code, str(e)) from e
    gray, words = rendered.gray, rendered.words
    check = None
    if verify and len(words) >= MIN_TEXT_WORDS:
        # The text-layer trust check (docs/TEXT_LAYER_TRUST_DESIGN.md): garbage, hidden words.
        h, w = gray.shape
        garbage = trust.garbage_fraction([t.text for t in words])
        shown = [t for t in words if trust.visible(gray, t.box.scaled(w, h))]
        check = {
            "garbage_fraction": round(garbage, 3),
            "hidden_words": len(words) - len(shown),
            "used": garbage <= trust.MAX_GARBAGE and len(shown) >= MIN_TEXT_WORDS,
        }
        words = shown if check["used"] else []
    if len(words) >= MIN_TEXT_WORDS:
        h, w = gray.shape
        tokens = tuple(tokens_from_text_layer(words, w, h))
        x = extract_fields(tokens, w, h, settings)
        art, notes = (rendered.art, rendered.annotations) if verify else (None, ())
        return PageReading(
            index, "text_layer", gray, tokens, rendered.dpi, None, check, x, None, art, notes
        )
    # A scan: no flattening (the page is already flat), but the same OCR and verdict as photos.
    # Also a page whose text layer failed the trust check.
    try:
        scan = parser.pdf(data, SCAN_DPI, index)
    except ParseRejected as e:
        raise InputRejected(e.code, str(e)) from e
    setup = _engine(engine)
    page = read_page(
        scan.gray,
        setup.engine,
        dpi=round(scan.dpi),
        views=setup.views,
        voters=setup.voters,
        voter_weight=setup.voter_weight,
    )
    readability = assess_readability(
        page.quality.text_height_px,
        page.words,
        unreadable_marks=len(page.recovery.unreadable),
    )
    h, w = scan.gray.shape
    tokens = tuple(tokens_from_consensus(page.words))
    x = extract_fields(tokens, w, h, settings, readability)
    return PageReading(
        index, "scan_ocr", scan.gray, tokens, scan.dpi, readability, check, x, _ocr_name(setup)
    )


def _document(
    readings: list[PageReading], group: Group, part: int, parts: int, total: int, digest: str,
    settings, engine,
) -> ProcessResult:  # fmt: skip
    """One document: its pages stacked into one tall page, extracted and checked as a whole."""
    pages = [readings[i] for i in group.pages]
    paths = {p.path for p in pages}
    path = paths.pop() if len(paths) == 1 else "mixed"
    readability = combine_readability([p.readability for p in pages])
    if len(pages) == 1:
        page = pages[0]
        gray, tokens, dpi, x = page.gray, page.tokens, page.dpi, page.extraction
    else:
        stacked = stack(pages)
        gray, tokens, dpi = stacked.gray, stacked.tokens, stacked.dpi
        x = extract_fields(tokens, stacked.width, stacked.height, settings, readability)
    checks = [p.check for p in pages if p.check is not None]
    check = None
    if checks:
        check = {
            "garbage_fraction": max(c["garbage_fraction"] for c in checks),
            "hidden_words": sum(c["hidden_words"] for c in checks),
            "used": all(c["used"] for c in checks),
        }
    if check is not None and any(p.path == "text_layer" for p in pages):
        x, check = _cross_check(x, gray, dpi, engine, check)
        x, check = _pen_marks(x, pages, tokens, gray.shape, dpi, check)
    reasons = []
    if group.uncertain:
        reasons.append("document_boundary_uncertain")
    if total > MAX_PAGES:
        reasons.append("pages_not_read")
    if reasons:
        x = with_review(x, {}, tuple(reasons))
    ocr = next((p.ocr for p in pages if p.ocr), None)
    return ProcessResult(
        x, path, total, readability, digest, gray, tokens, ocr, check,
        page_from=pages[0].index + 1, page_to=pages[-1].index + 1, part=part, parts=parts,
    )  # fmt: skip


def _cross_check(
    x: Extraction, gray: np.ndarray, dpi: float, engine, check: dict
) -> tuple[Extraction, dict]:
    """Each value word of the checked fields, read by OCR from the rendered page; a field whose
    text layer the pixels do not confirm goes to review."""
    crops = trust.crops_for(x.fields, gray, method="text_layer", items=x.line_items)
    try:
        mismatches = trust.cross_check(crops, lambda cs: _read_crops(engine, cs, dpi))
    except EngineUnavailable:
        return with_review(x, {}, ("text_layer_unverified",)), check | {"verified": False}
    fields = [m for m in mismatches if not m.field.startswith("item:")]
    items = ("line_items_text_layer_mismatch",) if len(fields) < len(mismatches) else ()
    x = with_review(x, {m.field: ("text_layer_mismatch",) for m in fields}, items)
    check = check | {
        "verified": True,
        "words_checked": len(crops),
        "mismatches": [m.to_dict() for m in mismatches],
    }
    return x, check


def _pen_marks(
    x: Extraction, pages: list[PageReading], tokens, shape: tuple[int, int], dpi: float, check: dict
) -> tuple[Extraction, dict]:
    """Values with something drawn on or beside them, and drawing notes anywhere on a page, go to
    review (pdf.marks, ADR-0080): the text layer still holds what was printed before the pen."""
    notes = sorted({kind for p in pages for kind, _ in p.annotations})
    found: dict[str, str] = {}
    places = _note_marks(pages, dpi)
    if any(p.art is not None for p in pages):
        art = pages[0].art if len(pages) == 1 else stack_art(pages, shape, dpi)
        values = [
            (name, e.box)
            for name, f in x.fields.items()
            if f.value is not None
            for e in f.evidence
            if e.role == "value" and e.method == "text_layer"
        ] + [
            (f"item:{item.line_index}:{e.role}", e.box)
            for item in x.line_items
            for e in item.evidence
            if e.role in trust.ITEM_ROLES and e.method == "text_layer"
        ]
        printed = [t.box for t in tokens if t.method == "text_layer"]
        found = marks.marked(art, printed, values)
        if found:
            places = marks.locate(art, printed, values, found) + places
    fields = {n: ("pen_mark",) for n in found if not n.startswith("item:")}
    reasons = ("line_items_pen_mark",) if len(fields) < len(found) else ()
    reasons += ("drawing_notes_on_page",) if notes else ()
    if not fields and not reasons:
        return x, check
    height, width = shape
    return with_review(x, fields, reasons), check | {
        "pen_marks": found,
        "drawing_notes": notes,
        # Where to look, for the review page: boxes in fractions of the page image.
        "mark_boxes": [
            {"kind": m.kind, "fields": list(m.fields), "bbox": _normalized(m.box, width, height)}
            for m in places
        ],
    }


def _note_marks(pages: list[PageReading], dpi: float) -> list[marks.Mark]:
    """The drawing notes, in pixels of the stacked pages (`stack`)."""
    out, offset = [], 0
    for p in pages:
        h, w = (round(side * dpi / p.dpi) for side in p.gray.shape)
        for kind, b in p.annotations:
            box = BBox(b.x0 * w, b.y0 * h + offset, b.x1 * w, b.y1 * h + offset)
            out.append(marks.Mark(kind, box))
        offset += h
    return out


def _read_crops(engine, crops, dpi: float = PDF_TEXT_DPI) -> list[list[str]]:
    """The main engine reads every crop; the voters read only the crops it did not confirm.
    The OCR engine starts here, only when there is something to check."""
    setup = _engine(engine)

    def read(engine, images) -> list[str]:
        words = engine.recognize_batch(images, 7, [round(dpi)] * len(images))
        return [" ".join(w.text for w in ws) for ws in words]

    readings = [[r] for r in read(setup.engine, [c.image for c in crops])]
    doubtful = [
        k
        for k, c in enumerate(crops)
        if trust.normalized(readings[k][0]) != trust.normalized(c.text)
    ]
    for voter in setup.voters:
        if doubtful:
            for k, r in zip(doubtful, read(voter, [crops[k].image for k in doubtful]), strict=True):
                readings[k].append(r)
    return readings


def _ocr_name(setup: OcrSetup) -> str:
    return setup.name + (f" (voter weight {setup.voter_weight:g})" if setup.voters else "")


def _engine(engine) -> OcrSetup:
    ocr = engine() if callable(engine) and not hasattr(engine, "recognize_batch") else engine
    if ocr is not None and not isinstance(ocr, OcrSetup):
        ocr = OcrSetup(ocr)
    if ocr is None:
        raise EngineUnavailable(
            "OCR is needed: install Tesseract, or build the Docker image "
            "(docker build -t documind/tesseract:5.5 -f docker/tesseract.Dockerfile docker)"
        )
    return ocr


def _normalized(box: BBox, width: float, height: float) -> dict:
    n = box.normalized(width, height)
    return {k: round(getattr(n, k), 4) for k in ("x0", "y0", "x1", "y1")}
