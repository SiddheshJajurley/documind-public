"""Shared fixtures: synthetic invoices rendered once per test session."""

import numpy as np
import pypdfium2 as pdfium
import pytest

from documind.pdf.text_layer import TextWord, extract_words, render_gray
from documind.synth.invoice import SyntheticInvoice, make_invoice

DPI = 200


@pytest.fixture(scope="session")
def invoice() -> SyntheticInvoice:
    return make_invoice(seed=1)


@pytest.fixture(scope="session")
def invoice_page(invoice: SyntheticInvoice) -> tuple[np.ndarray, list[TextWord]]:
    """The invoice rendered at 200 DPI in grayscale, with its text-layer words."""
    pdf = pdfium.PdfDocument(invoice.pdf)
    page = pdf[0]
    return render_gray(page, DPI), extract_words(page)
