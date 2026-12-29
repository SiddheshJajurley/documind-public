"""Cases A and B end to end with real Tesseract. Skipped when no engine is available."""

import pypdfium2 as pdfium
import pytest

from documind.ocr.readability import Action
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import render_gray
from documind.pipeline.photo import read_photo
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt

pytestmark = pytest.mark.engine
ENGINE = TesseractEngine.autodetect()
needs_engine = pytest.mark.skipif(ENGINE is None, reason="no Tesseract (native or Docker image)")


@pytest.fixture(scope="module")
def receipt_render():
    receipt = make_receipt(5)
    return receipt, render_gray(pdfium.PdfDocument(receipt.pdf)[0], 300)


@needs_engine
def test_case_a_clear_photo_reads_the_total(receipt_render) -> None:
    receipt, gray = receipt_render
    photo = photograph(gray, PhotoConditions("A", 1700, tilt_deg=6, perspective=0.08), seed=1)
    result = read_photo(photo.image, ENGINE)
    texts = {w.text for w in result.page.consensus.words}
    assert receipt.key_values["total"] in texts
    assert result.readability.action != Action.RETAKE_PHOTO


@needs_engine
def test_case_b_receipt_too_far_away_asks_for_a_new_photo(receipt_render) -> None:
    _, gray = receipt_render
    photo = photograph(gray, PhotoConditions("B", 380, tilt_deg=-4, perspective=0.05), seed=1)
    result = read_photo(photo.image, ENGINE)
    assert result.readability.action == Action.RETAKE_PHOTO
    assert "insufficient_resolution" in result.readability.reasons
