"""Runs real Tesseract. Skipped when neither a native install nor the Docker image is found."""

import pytest

from documind.evaluation.ocr_metrics import LabeledBox, score_words
from documind.imaging.views import BASE, SPARSE, UPSCALED_SHARP
from documind.ocr.multiview import read_page
from documind.ocr.tesseract import TesseractEngine

pytestmark = pytest.mark.engine

ENGINE = TesseractEngine.autodetect()
OCR_CONSENSUS_BAR = 0.94  # word accuracy of the consensus on a clean invoice (see the test)
needs_engine = pytest.mark.skipif(ENGINE is None, reason="no Tesseract (native or Docker image)")


@needs_engine
def test_engine_reports_its_version() -> None:
    assert ENGINE.version().startswith("tesseract 5")


@needs_engine
def test_batch_returns_one_result_per_image_in_order(invoice_page) -> None:
    gray, _ = invoice_page
    top, bottom = gray[:400], gray[-400:]
    blank = gray[:50, :50] * 0 + 255
    results = ENGINE.recognize_batch([top, blank, bottom], psm=3, dpi=[200, 200, 200])
    assert len(results) == 3
    assert any(w.text == "INVOICE" for w in results[0])
    assert results[1] == []


@needs_engine
def test_persistent_mode_gives_the_same_words_and_is_safe_in_parallel(invoice_page) -> None:
    from concurrent.futures import ThreadPoolExecutor

    gray, _ = invoice_page
    crops = [gray[i * 300 : i * 300 + 400] for i in range(4)]
    expected = [[w.text for w in ws] for ws in ENGINE.recognize_batch(crops, 3, [200] * 4)]
    persistent = TesseractEngine.autodetect(persistent=True, threads=2)
    with persistent:
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda c: persistent.recognize_batch([c], 3, [200])[0], crops))
    assert [[w.text for w in ws] for ws in got] == expected


@needs_engine
def test_consensus_reads_a_clean_invoice(invoice_page) -> None:
    gray, words = invoice_page
    height, width = gray.shape
    truth = [LabeledBox(w.text, w.box.scaled(width, height)) for w in words]
    page = read_page(gray, ENGINE, dpi=200, views=(BASE, SPARSE, UPSCALED_SHARP))
    predicted = [LabeledBox(w.text, w.box) for w in page.consensus.words]
    score = score_words(truth, predicted)
    # 0.94, re-baselined (ADR-0071, owner's decision 2026-11-14): the old 0.95 was met only
    # with Windows' system fonts. With PDFium's built-in fonts, as production renders, this page
    # reads 50 of 53 words (0.943) on Windows, in the production image and on CI alike.
    assert score.word_accuracy >= OCR_CONSENSUS_BAR, score


@needs_engine
def test_the_bar_fails_on_one_more_misread_word(invoice_page) -> None:
    """The re-baselined bar still catches a regression: drop one more correctly read word from
    the same consensus and the score falls below OCR_CONSENSUS_BAR (49 of 53 is 0.925)."""
    gray, words = invoice_page
    height, width = gray.shape
    truth = [LabeledBox(w.text, w.box.scaled(width, height)) for w in words]
    page = read_page(gray, ENGINE, dpi=200, views=(BASE, SPARSE, UPSCALED_SHARP))
    predicted = [LabeledBox(w.text, w.box) for w in page.consensus.words]
    baseline = score_words(truth, predicted)
    assert baseline.word_accuracy >= OCR_CONSENSUS_BAR
    truth_texts = {t.text for t in truth}
    first_right = next(k for k, p in enumerate(predicted) if p.text in truth_texts)
    worse = score_words(truth, predicted[:first_right] + predicted[first_right + 1 :])
    assert worse.correct == baseline.correct - 1
    assert worse.word_accuracy < OCR_CONSENSUS_BAR, worse
