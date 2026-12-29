"""End to end: a digital PDF or a phone photo -> validated fields with evidence."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from documind.extraction.extract import Extraction, ExtractionSettings, extract_fields
from documind.extraction.tokens import tokens_from_consensus, tokens_from_text_layer
from documind.imaging.views import ViewSpec
from documind.ocr.base import OcrEngine
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.photo import PHOTO_DPI, PhotoResult, read_photo
from documind.pipeline.reread_items import reread_items


def extract_from_pdf(
    pdf: bytes | str | Path,
    settings: ExtractionSettings | None = None,
    page: int = 0,
    dpi: int = 200,
) -> Extraction:
    """A digital PDF: the text layer is exact, so no OCR and no readability verdict."""
    gray, words = read_pdf_page(pdf, page, dpi)
    height, width = gray.shape
    return extract_fields(tokens_from_text_layer(words, width, height), width, height, settings)


@dataclass(frozen=True)
class OcrSetup:
    """Which OCR reads a page: the main engine (its views, unread-ink recovery and the amount
    re-read), other engines that vote once each, and fixed views (None: planned from quality).
    docs/SECOND_OCR_ENGINE_DESIGN.md."""

    engine: OcrEngine
    voters: tuple[OcrEngine, ...] = ()
    views: tuple[ViewSpec, ...] | None = None
    voter_weight: float = 1.0  # each voter's say, against 1 per view of the main engine

    @property
    def name(self) -> str:
        return "+".join([self.engine.name, *(v.name for v in self.voters)])

    def version(self) -> str:
        return " + ".join(e.version() for e in (self.engine, *self.voters))

    def close(self) -> None:
        for e in (self.engine, *self.voters):
            close = getattr(e, "close", None)
            if close is not None:
                close()


def extract_from_photo(
    photo: np.ndarray,
    engine: OcrEngine | OcrSetup,
    settings: ExtractionSettings | None = None,
    reread: bool = True,
) -> tuple[PhotoResult, Extraction]:
    """`reread`: when the line items do not verify, re-read the amount column
    (docs/ITEM_REREAD_DESIGN.md)."""
    setup = engine if isinstance(engine, OcrSetup) else OcrSetup(engine)
    engine = setup.engine
    result = read_photo(
        photo, engine, views=setup.views, voters=setup.voters, voter_weight=setup.voter_weight
    )
    height, width = result.rectified.image.shape
    tokens = tokens_from_consensus(result.page.words)
    extraction = extract_fields(tokens, width, height, settings, result.readability)
    if reread:
        extraction = reread_items(
            result.rectified.image,
            tokens,
            extraction,
            engine,
            PHOTO_DPI,
            settings,
            result.readability,
        )
    return result, extraction
