"""A second OCR engine votes in the consensus like one more view (SECOND_OCR_ENGINE_DESIGN)."""

import numpy as np

from documind.domain.geometry import BBox
from documind.imaging.views import BASE
from documind.ocr.base import OcrWord
from documind.ocr.multiview import read_page


class FixedEngine:
    """Returns the same words for any page; a crop returns nothing."""

    def __init__(self, name: str, text: str):
        self.name, self.text = name, text

    def version(self) -> str:
        return self.name

    def recognize_batch(self, images, psm, dpi, charset=None):
        if psm in (7, 8):
            return [[] for _ in images]
        return [[OcrWord(self.text, 0.95, BBox(100, 100, 200, 130), 0)] for _ in images]


def test_a_second_engine_is_one_more_voter() -> None:
    page = np.full((400, 600), 255, np.uint8)
    page[100:130, 100:200] = 0  # some ink where the word is
    one = read_page(page, FixedEngine("tess", "7.13"), dpi=300, views=(BASE,), recover=False)
    two = read_page(
        page,
        FixedEngine("tess", "7.13"),
        dpi=300,
        views=(BASE,),
        recover=False,
        voters=(FixedEngine("rapid", "7.13"),),
    )
    assert set(two.per_view) == {"base", "rapid"}
    [word] = two.consensus.words
    assert word.text == "7.13" and word.support == 2 and word.n_views == 2
    assert one.consensus.words[0].n_views == 1


def test_engines_that_disagree_lower_the_agreement() -> None:
    page = np.full((400, 600), 255, np.uint8)
    reading = read_page(
        page,
        FixedEngine("tess", "Hels"),
        dpi=300,
        views=(BASE,),
        recover=False,
        voters=(FixedEngine("rapid", "7.13"),),
    )
    [word] = reading.consensus.words
    assert word.agreement < 0.75  # neither reading is trusted on its own


def test_a_heavier_voter_outvotes_one_view() -> None:
    page = np.full((400, 600), 255, np.uint8)
    page[100:130, 100:200] = 0
    reading = read_page(
        page,
        FixedEngine("tess", "Hels"),
        dpi=300,
        views=(BASE,),
        recover=False,
        voters=(FixedEngine("rapid", "7.13"),),
        voter_weight=2.0,
    )
    [word] = reading.consensus.words
    assert word.text == "7.13"


def test_tesseract_plus_rapid_is_the_default(monkeypatch) -> None:
    from documind.pipeline import process

    monkeypatch.delenv("DOCUMIND_OCR", raising=False)
    assert process.LazyEngine().choice == "tesseract+rapid"
    monkeypatch.setenv("DOCUMIND_OCR", "tesseract")
    assert process.LazyEngine().choice == "tesseract"


def test_without_rapidocr_the_default_reads_with_tesseract_alone(monkeypatch) -> None:
    from documind.ocr import rapid, tesseract
    from documind.ocr.base import OcrEngineError
    from documind.pipeline import process

    def missing():
        raise OcrEngineError("RapidOCR is not installed")

    monkeypatch.setattr(rapid, "RapidOcrEngine", missing)
    tess = FixedEngine("tesseract", "x")
    monkeypatch.setattr(tesseract.TesseractEngine, "autodetect", staticmethod(lambda **_: tess))
    setup = process._build_setup("tesseract+rapid")
    assert setup.engine is tess and setup.voters == ()
    assert process._ocr_name(setup) == "tesseract"


def test_the_output_names_the_ocr_setup() -> None:
    from documind.pipeline import process
    from documind.pipeline.extract import OcrSetup

    setup = OcrSetup(FixedEngine("tesseract", "x"), voters=(FixedEngine("rapidocr", "x"),))
    assert process._ocr_name(setup) == "tesseract+rapidocr (voter weight 1)"


def test_a_new_ocr_setup_reads_a_stored_file_again(monkeypatch) -> None:
    from documind.config import settings_sha256
    from documind.extraction.extract import ExtractionSettings
    from documind.pipeline.process import ocr_setup_id

    monkeypatch.delenv("DOCUMIND_OCR", raising=False)
    monkeypatch.delenv("DOCUMIND_OCR_VOTER_WEIGHT", raising=False)
    assert ocr_setup_id() == "tesseract+rapid-w2"
    assert ocr_setup_id("tesseract") == "tesseract"
    settings = ExtractionSettings()
    assert settings_sha256(settings, True, "tesseract") != settings_sha256(
        settings, True, "tesseract+rapid-w2"
    )
