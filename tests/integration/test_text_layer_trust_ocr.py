"""The text-layer trust check with real OCR on hostile PDFs (marker `engine`; E26)."""

import datetime as dt

import pytest

from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import LazyEngine, process_bytes
from documind.synth.hostile import make_hostile

pytestmark = pytest.mark.engine

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


@pytest.fixture(scope="module")
def engine():
    engine = LazyEngine("tesseract")
    if engine() is None:
        pytest.skip("Tesseract is not available")
    yield engine
    engine.close()


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("layer_number", "document_number:text_layer_mismatch"),
        ("layer_amounts", "total:text_layer_mismatch"),
        ("covered_number", "document_number:text_layer_mismatch"),
    ],
)
def test_a_text_layer_that_differs_from_the_page_goes_to_review(engine, kind, reason) -> None:
    result = process_bytes(make_hostile(3001, kind).pdf, SETTINGS, engine)
    assert result.extraction.decision.action == "human_review"
    assert reason in result.extraction.decision.reasons


def test_an_honest_searchable_scan_is_still_accepted(engine) -> None:
    h = make_hostile(3001, "searchable_scan")
    result = process_bytes(h.pdf, SETTINGS, engine)
    assert result.extraction.decision.action == "accept"
    assert result.text_layer_check["mismatches"] == []


def test_a_garbage_layer_is_read_by_ocr_instead(engine) -> None:
    h = make_hostile(3001, "garbage_layer")
    result = process_bytes(h.pdf, SETTINGS, engine)
    assert result.path == "scan_ocr" and result.text_layer_check["used"] is False
    assert result.extraction.fields["total"].value is not None
    assert str(result.extraction.fields["total"].value) == h.gold["total"]
