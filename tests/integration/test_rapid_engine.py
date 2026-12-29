"""The RapidOCR adapter on a real rendered receipt (marker `engine`; skipped when the
package is not installed)."""

import pytest

from documind.pdf.text_layer import read_pdf_page
from documind.synth.receipt import make_receipt

pytestmark = pytest.mark.engine
pytest.importorskip("rapidocr")


@pytest.fixture(scope="module")
def engine():
    from documind.ocr.rapid import RapidOcrEngine

    return RapidOcrEngine()


def test_a_page_gives_words_with_boxes_inside_the_image(engine) -> None:
    gray, _ = read_pdf_page(make_receipt(301).pdf, 0, 300)
    [words] = engine.recognize_batch([gray], psm=3, dpi=[300])
    texts = {w.text for w in words}
    assert "TOTAL" in texts and "SUBTOTAL" in texts
    h, w = gray.shape
    assert all(
        0 <= x.box.x0 < x.box.x1 <= w + 1 and 0 <= x.box.y0 < x.box.y1 <= h + 1 for x in words
    )
    assert len({x.line_id for x in words}) > 10


def test_a_line_crop_is_read_without_detection(engine) -> None:
    receipt = make_receipt(301)
    gray, words = read_pdf_page(receipt.pdf, 0, 300)
    total = next(w for w in words if w.text == receipt.key_values["total"])
    h, w = gray.shape
    b = total.box.scaled(w, h)
    crop = gray[int(b.y0) - 6 : int(b.y1) + 6, int(b.x0) - 6 : int(b.x1) + 6]
    [read] = engine.recognize_batch([crop], psm=7, dpi=[300])
    assert [x.text for x in read] == [receipt.key_values["total"]]


def test_a_blank_page_or_crop_gives_no_words_not_an_error(engine) -> None:
    import numpy as np

    blank = np.full((300, 400), 255, np.uint8)
    assert engine.recognize_batch([blank], psm=3, dpi=[300]) == [[]]
    assert engine.recognize_batch([blank[:40]], psm=7, dpi=[300]) in ([[]], [[w] for w in []])


def test_a_page_read_after_a_crop_still_uses_detection(engine) -> None:
    # RapidOCR keeps options between calls: a crop read (no detection) used to leave later pages
    # unreadable.
    receipt = make_receipt(302)
    gray, _ = read_pdf_page(receipt.pdf, 0, 300)
    engine.recognize_batch([gray[100:160, 100:500]], psm=7, dpi=[300])
    [words] = engine.recognize_batch([gray], psm=3, dpi=[300])
    assert len(words) > 30 and "TOTAL" in {w.text for w in words}
