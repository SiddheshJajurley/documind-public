"""Two bugs found on public invoices (ZUGFeRD, invoice2data and Northwind samples, 2026-12-22).

1. PDFium's box of "_" lies below the letters, so the word splitter ended the word there:
   "invoice_number_1" became "invoice", "_", "number", "_", "1", and the document was *accepted*
   with the number "1". A Flipkart invoice lost the start of its number the same way.
2. A "Total Price" column heading was read as a total label with the first row's amount below it,
   so an invoice with several rows had two different totals: a conflict, and no total."""

import datetime as dt
from decimal import Decimal

import pypdfium2 as pdfium
import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token
from documind.pdf.text_layer import extract_words
from documind.synth.pdf import TextRun, write_pdf

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def words_of(text: str, font: str = "Helvetica", size: float = 10) -> list[str]:
    page = pdfium.PdfDocument(write_pdf([TextRun(60, 700, size, text)], font, 595, 842))[0]
    return [w.text for w in extract_words(page)]


@pytest.mark.parametrize("font", ["Helvetica", "Times-Roman", "Courier"])
@pytest.mark.parametrize(
    "text", ["# invoice_number_1", "#BLR_WFLD20151000982590", "PO aaa_bbb x_1", "INV_2026_0007"]
)
def test_an_underscore_inside_a_word_does_not_end_it(text: str, font: str) -> None:
    assert words_of(text, font) == text.split()


@pytest.mark.parametrize("text", ["Total____5.00", "Signed: ________", "Name __ 12"])
def test_a_fill_in_line_is_not_part_of_the_words_beside_it(text: str) -> None:
    """A run of underscores is a blank to fill in: it never glues a label to its value."""
    letters = [w for w in words_of(text) if any(c.isalnum() for c in w)]
    assert letters == text.replace("_", " ").split()


def page(*lines: list[tuple[float, str]]) -> list[Token]:
    tokens = []
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                box = BBox(x, y, x + 12 * len(word), y + 22)
                tokens.append(Token(f"t{len(tokens)}", word, box, 1.0, "text_layer"))
                x += 12 * len(word) + 10
    return tokens


def run(*lines: list[tuple[float, str]]):
    return extract_fields(page(*lines), 900, 1200, SETTINGS)


HEAD = ([(20, "INVOICE")], [(20, "Invoice Number: 11076")], [(20, "Invoice Date: 2018-05-06")])


@pytest.mark.parametrize(
    "header",
    [
        [(20, "Product Name"), (300, "Unit Price"), (500, "Quantity"), (650, "Total Price")],
        [(20, "Description"), (300, "Rate"), (500, "Qty"), (650, "Total")],
        [(20, "Item"), (300, "Price"), (500, "Quantity"), (650, "Total Amount")],
    ],
)
def test_a_total_column_heading_is_not_the_total(header) -> None:
    x = run(
        *HEAD,
        header,
        [(20, "Boysenberry Spread"), (300, "$25.00"), (500, "20"), (650, "$500.00")],
        [(20, "Tofu"), (300, "$23.25"), (500, "20"), (650, "$465.00")],
        [(20, "Total:"), (650, "$965.00")],
    )
    assert x.fields["total"].value == Decimal("965.00")
    assert [c.raw_text for c in x.fields["total"].candidates] == ["$965.00"]
    assert [i.amount for i in x.line_items] == [Decimal("500.00"), Decimal("465.00")]


def test_a_tax_column_heading_is_not_the_tax() -> None:
    x = run(
        *HEAD,
        [(20, "Description"), (300, "Qty"), (400, "Price"), (530, "VAT"), (650, "Amount")],
        [(20, "Paper"), (300, "2"), (400, "10.00"), (530, "4.60"), (650, "20.00")],
        [(20, "Pens"), (300, "1"), (400, "10.00"), (530, "2.30"), (650, "10.00")],
        [(20, "Subtotal"), (650, "30.00")],
        [(20, "VAT"), (650, "6.90")],
        [(20, "Total"), (650, "36.90")],
    )
    assert x.fields["tax"].value == Decimal("6.90")
    assert x.fields["total"].value == Decimal("36.90")


@pytest.mark.parametrize("label", ["Total Price", "Total Price:", "Item Total:", "Total Amount"])
def test_a_total_printed_below_its_own_label_is_still_found(label: str) -> None:
    """Not a table heading: no other column is named on the line."""
    x = run(*HEAD, [(20, "Consulting services")], [(600, label)], [(600, "57.94")])
    assert x.fields["total"].value == Decimal("57.94")


def test_a_summary_line_with_its_amount_is_never_a_heading() -> None:
    x = run(*HEAD, [(20, "Total price for quantity 3"), (650, "57.94")])
    assert x.fields["total"].value == Decimal("57.94")
