from decimal import Decimal

import numpy as np
import pypdfium2 as pdfium
import pytest

from documind.pdf.text_layer import UnsupportedPageError, extract_words, read_pdf_page
from documind.synth.invoice import make_invoice


def test_same_seed_same_invoice_different_seed_different_invoice() -> None:
    assert make_invoice(7).pdf == make_invoice(7).pdf
    assert make_invoice(7).pdf != make_invoice(8).pdf


def test_totals_add_up(invoice) -> None:
    def amount(key: str) -> Decimal:
        return Decimal(invoice.key_values[key].replace(",", ""))

    assert amount("subtotal") + amount("tax") == amount("total")


def test_text_layer_returns_every_drawn_word_in_order(invoice, invoice_page) -> None:
    _, words = invoice_page
    drawn = [token for run in invoice.runs for token in run.text.split()]
    assert [w.text for w in words] == drawn
    assert all(0 <= v <= 1 for w in words for v in (w.box.x0, w.box.y0, w.box.x1, w.box.y1))


@pytest.mark.parametrize("seed", range(100, 110))
def test_text_layer_words_match_the_drawn_words_in_every_font(seed: int) -> None:
    """Covers Helvetica, Times and fixed-pitch Courier, whose wide letter spacing once split
    "336.05" into "336." and "05"."""
    invoice = make_invoice(seed)
    words = extract_words(pdfium.PdfDocument(invoice.pdf)[0])
    assert [w.text for w in words] == [t for run in invoice.runs for t in run.text.split()]


def test_reading_pdfs_from_several_threads_is_safe() -> None:
    """Without the lock, 4 threads crashed the process with exit code 3 (PDFium is not
    thread-safe). Reaching the asserts at all is part of the test."""
    from concurrent.futures import ThreadPoolExecutor

    pdfs = [make_invoice(seed).pdf for seed in range(4)]

    def work(pdf: bytes) -> int:
        return sum(len(read_pdf_page(pdf, 0, 100)[1]) for _ in range(5))

    with ThreadPoolExecutor(4) as pool:
        counts = list(pool.map(work, pdfs))
    expected = [5 * len(read_pdf_page(pdf, 0, 100)[1]) for pdf in pdfs]
    assert counts == expected


def test_every_word_box_lands_on_ink(invoice_page) -> None:
    """Guards the y-flip: with PDF's bottom-left origin used as-is, no box would hit text."""
    gray, words = invoice_page
    height, width = gray.shape
    for w in words:
        region = gray[
            int(w.box.y0 * height) : int(w.box.y1 * height) + 1,
            int(w.box.x0 * width) : int(w.box.x1 * width) + 1,
        ]
        assert (region < 128).mean() > 0.05, w.text


def test_rotated_pages_are_refused_rather_than_misplaced(invoice) -> None:
    pdf = pdfium.PdfDocument(invoice.pdf)
    page = pdf[0]
    page.set_rotation(90)
    with pytest.raises(UnsupportedPageError):
        extract_words(page)


def test_render_size_matches_dpi(invoice_page) -> None:
    gray, _ = invoice_page
    # A4 is 595 x 842 points; 200 DPI gives 595 * 200 / 72 = 1652.8 -> 1653 px wide.
    assert gray.shape == (2339, 1653)
    assert gray.dtype == np.uint8
