import numpy as np
import pytest

from documind.domain.geometry import BBox
from documind.ocr.base import OcrEngineError
from documind.ocr.tesseract import TesseractEngine, parse_tsv

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)
TSV = "\n".join(
    [
        HEADER,
        "1\t1\t0\t0\t0\t0\t0\t0\t1653\t2339\t-1\t",  # page container
        "4\t1\t1\t1\t1\t0\t100\t50\t300\t30\t-1\t",  # line container
        "5\t1\t1\t1\t1\t1\t100\t50\t120\t30\t96.5\tTotal",
        "5\t1\t1\t1\t1\t2\t230\t50\t170\t30\t91\t1,476.00",
        "5\t1\t1\t1\t1\t3\t410\t50\t5\t30\t40\t ",  # empty text: skipped
        "1\t2\t0\t0\t0\t0\t0\t0\t800\t600\t-1\t",
        "5\t2\t3\t1\t2\t1\t10\t20\t30\t40\t88\t2",
    ]
)


def test_words_are_grouped_by_page_with_boxes_and_scaled_confidence() -> None:
    pages = parse_tsv(TSV)
    assert sorted(pages) == [1, 2]
    total, amount = pages[1]
    assert (total.text, total.confidence, total.box) == ("Total", 0.965, BBox(100, 50, 220, 80))
    assert amount.text == "1,476.00" and total.line_id == amount.line_id
    [digit] = pages[2]
    assert digit.text == "2" and digit.line_id != total.line_id


def test_unexpected_output_is_an_error_not_an_empty_result() -> None:
    with pytest.raises(OcrEngineError):
        parse_tsv("this is not tesseract output")


def test_batch_needs_one_dpi_per_image() -> None:
    engine = TesseractEngine(docker_image="not-used")
    with pytest.raises(ValueError):
        engine.recognize_batch([np.zeros((5, 5), np.uint8)] * 2, psm=3, dpi=[200])
