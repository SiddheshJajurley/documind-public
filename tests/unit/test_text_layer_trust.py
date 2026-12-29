"""The text-layer trust check (docs/TEXT_LAYER_TRUST_DESIGN.md): garbage layers, hidden words,
and value words the rendered page does not confirm."""

import datetime as dt

import numpy as np

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings
from documind.pdf import trust
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline import process
from documind.pipeline.process import EngineUnavailable, process_bytes
from documind.synth.hostile import make_hostile
from documind.synth.invoice import make_invoice

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def fields(result) -> dict:
    return {name: f.value for name, f in result.extraction.fields.items()}


def test_a_garbage_layer_is_recognised() -> None:
    _, words = read_pdf_page(make_hostile(3000, "garbage_layer").pdf, 0, 100)
    assert trust.garbage_fraction([w.text for w in words]) == 1.0
    _, words = read_pdf_page(make_invoice(3000).pdf, 0, 100)
    assert trust.garbage_fraction([w.text for w in words]) == 0.0


def test_white_text_is_not_visible_and_printed_text_is() -> None:
    gray, words = read_pdf_page(make_hostile(3000, "white_text").pdf, 0, 200)
    h, w = gray.shape
    hidden = [t.text for t in words if not trust.visible(gray, t.box.scaled(w, h))]
    assert hidden == ["Invoice", "No:", "INV-0000-0001", "Total", "EUR", "1.00"]


def test_cross_check_flags_a_word_no_engine_confirms() -> None:
    image = np.zeros((10, 10), np.uint8)
    crops = [
        trust.Crop("total", "1,234.56", image),
        trust.Crop("document_number", "INV-2025-5037", image),
    ]
    readings = [["1.234.56"], ["INV-2025-5038", "INV-2025-5038"]]  # punctuation is not a mismatch
    [m] = trust.cross_check(crops, lambda cs: readings)
    assert m.field == "document_number" and m.ocr == ("INV-2025-5038", "INV-2025-5038")


def test_hidden_white_text_is_dropped_so_the_invoice_is_accepted() -> None:
    h = make_hostile(3000, "white_text")
    result = process_bytes(h.pdf, SETTINGS, None)
    assert result.text_layer_check["hidden_words"] == 6
    assert result.extraction.decision.action == "accept"
    assert fields(result)["document_number"] == h.gold["document_number"]
    # Without the check, the hidden "Invoice No" conflicts with the printed one.
    off = process_bytes(h.pdf, SETTINGS, None, verify_text_layer=False)
    assert "document_number:field_conflict" in off.extraction.decision.reasons


def test_a_value_the_page_does_not_show_goes_to_review(monkeypatch) -> None:
    h = make_hostile(3000, "layer_number")  # the page shows another number than the layer

    def read(engine, crops, dpi=200):
        return [
            [h.gold["document_number"] if c.field == "document_number" else c.text] for c in crops
        ]

    monkeypatch.setattr(process, "_read_crops", read)
    result = process_bytes(h.pdf, SETTINGS, None)
    assert result.extraction.decision.action == "human_review"
    assert result.extraction.decision.reasons == ("document_number:text_layer_mismatch",)
    [m] = result.text_layer_check["mismatches"]
    assert m["ocr"] == [h.gold["document_number"]]


def test_without_ocr_a_text_layer_is_not_accepted_unchecked(monkeypatch) -> None:
    def unavailable(engine, crops, dpi=200):
        raise EngineUnavailable("no OCR")

    monkeypatch.setattr(process, "_read_crops", unavailable)
    result = process_bytes(make_invoice(3000).pdf, SETTINGS, None)
    assert result.extraction.decision.action == "human_review"
    assert "text_layer_unverified" in result.extraction.decision.reasons
    assert result.text_layer_check["verified"] is False


def test_the_check_is_in_the_output() -> None:
    out = process_bytes(make_invoice(3000).pdf, SETTINGS, None).to_dict()
    check = out["source"]["text_layer_check"]
    assert check["used"] and check["verified"] and check["mismatches"] == []
    assert check["words_checked"] >= 7


def test_a_box_outside_the_page_is_not_visible() -> None:
    assert not trust.visible(np.zeros((10, 10), np.uint8), BBox(20, 20, 30, 30))


def test_a_pdf_with_two_invoices_gives_two_results_and_never_drops_one() -> None:
    # Stage 6.0/6.1: two invoices in one PDF were accepted with the second silently dropped.
    import io

    import pypdfium2 as pdfium

    from documind.pipeline.process import process_all

    doc = pdfium.PdfDocument.new()
    for seed in (8000, 8001):
        src = pdfium.PdfDocument(make_invoice(seed).pdf)
        doc.import_pages(src)
        src.close()
    buffer = io.BytesIO()
    doc.save(buffer)
    parts = process_all(buffer.getvalue(), SETTINGS, None)
    assert [(p.page_from, p.page_to, p.part, p.parts) for p in parts] == [
        (1, 1, 0, 2),
        (2, 2, 1, 2),
    ]
    numbers = [p.extraction.fields["document_number"].value for p in parts]
    assert numbers == [make_invoice(8000).key_values["invoice_number"],
                       make_invoice(8001).key_values["invoice_number"]]  # fmt: skip
    # The old single-result entry point never pretends the file held one document.
    first = process_bytes(buffer.getvalue(), SETTINGS, None)
    assert "more_documents_in_file" in first.extraction.decision.reasons


# --- audit F-02 (R-03): what changes a value is compared, not only letters and digits -------

import pytest  # noqa: E402


@pytest.mark.parametrize(
    ("field", "layer", "page", "same"),
    [
        ("total", "12340.0", "1234.00", False),  # the decimal point moved: ten times the total
        ("total", "-1,000.00", "1,000.00", False),  # the sign is lost
        ("total", "(1,000.00)", "1,000.00", False),
        ("total", "1,234.56", "1.234.56", True),  # a separator misread: harmless, as before
        ("total", "1.234,56", "1,234.56", True),
        ("date", "10/2/2026", "1/02/2026", False),  # 10 Feb is not 1 Feb
        ("date", "14 Oct 2026", "14 OCT 2026", True),
        ("document_number", "INV-2025-5037", "INV 2025 5037", True),
        ("item:2:amount", "12.50", "1250", False),
        ("item:2:unit_price", "4.5", "4.50", False),
    ],
)
def test_same_reading_compares_sign_decimals_and_date_numbers(field, layer, page, same) -> None:
    assert trust.same_reading(field, layer, page) is same


def test_the_currency_code_is_checked() -> None:
    assert "currency" in trust.CHECKED_FIELDS
    image = np.zeros((5, 5), np.uint8)
    [m] = trust.cross_check([trust.Crop("currency", "EUR", image)], lambda cs: [["USD"]])
    assert m.field == "currency"


def _reads_but(field_prefix: str, shown: str):
    """An engine that reads every crop as written, except one field the page prints otherwise."""

    def read(engine, crops, dpi=200):
        return [[shown if c.field.startswith(field_prefix) else c.text] for c in crops]

    return read


def test_a_total_the_page_prints_ten_times_smaller_goes_to_review(monkeypatch) -> None:
    invoice = make_invoice(3001)
    accepted = process_bytes(invoice.pdf, SETTINGS, None)
    assert accepted.extraction.decision.action == "accept"
    total = accepted.extraction.fields["total"].value
    shifted = f"{total * 10:.1f}"  # the layer's digits, the decimal point one place over
    monkeypatch.setattr(process, "_read_crops", _reads_but("total", shifted))
    result = process_bytes(invoice.pdf, SETTINGS, None)
    assert result.extraction.decision.action == "human_review"
    assert "total:text_layer_mismatch" in result.extraction.decision.reasons


def test_a_line_item_amount_the_page_does_not_show_goes_to_review(monkeypatch) -> None:
    invoice = make_invoice(3002)
    base = process_bytes(invoice.pdf, SETTINGS, None)
    assert base.extraction.decision.action == "accept" and base.extraction.line_items
    checked = [c.field for c in trust.crops_for(
        base.extraction.fields, np.zeros((4000, 4000), np.uint8), items=base.extraction.line_items
    )]  # fmt: skip
    assert any(f.startswith("item:") for f in checked)
    first = next(f for f in checked if f.endswith(":amount"))
    monkeypatch.setattr(process, "_read_crops", _reads_but(first, "999999"))
    result = process_bytes(invoice.pdf, SETTINGS, None)
    assert result.extraction.decision.action == "human_review"
    assert "line_items_text_layer_mismatch" in result.extraction.decision.reasons
