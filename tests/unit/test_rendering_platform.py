"""Sprint 1, S2 (ADR-0071): a PDF page renders to the same image on every platform.

The expected hashes were taken in the production image (documind/app, Linux) with the locked
pypdfium2 (5.14.0). Before the fix, Windows drew unembedded standard fonts with its own system
fonts and these hashes differed there. A pypdfium2 upgrade may change them: then retake them in
the production image, never on a developer machine."""

import hashlib

import pypdfium2 as pdfium
import pytest

from documind.pdf.text_layer import render_gray
from documind.synth.invoice import make_invoice

LINUX = {  # seed: (standard font, sha256 of the 200 DPI grayscale render)
    1: ("Helvetica", "b23ad60f2533d923be243fe029630598d34e59a3af95b1d9b372da8791ddf63c"),
    5: ("Courier", "86c18355dab37027b2c6d155dd2aaada675013e86e7465e6a39a0a620f96d634"),
    7: ("Times-Roman", "512b815a4c47a8b8707b766f8cdfe41bc6819ccbf0f7165b3ad5b1319698977e"),
}


@pytest.mark.parametrize("seed", sorted(LINUX))
def test_a_page_renders_as_in_production_on_every_platform(seed) -> None:
    font, expected = LINUX[seed]
    invoice = make_invoice(seed)
    assert invoice.font == font
    image = render_gray(pdfium.PdfDocument(invoice.pdf)[0], 200)
    assert hashlib.sha256(image.tobytes()).hexdigest() == expected
