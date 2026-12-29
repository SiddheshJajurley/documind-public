"""Field extraction on hand-built pages (layouts the synthetic generators never print), on every
synthetic receipt and invoice, and with injected errors."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.model import Status
from documind.extraction.tokens import Token
from documind.ocr.readability import Action, ReadabilityReport
from documind.pipeline.extract import extract_from_pdf
from documind.synth.invoice import make_invoice
from documind.synth.receipt import make_receipt

TODAY = dt.date(2026, 12, 31)
DMY = ExtractionSettings(date_order="DMY", today=TODAY)
UNSET = ExtractionSettings(today=TODAY)


def page(*lines: list[tuple[float, str]], agreement: dict[str, float] | None = None) -> list[Token]:
    """Build tokens: each line is [(x, "text with spaces"), ...]; lines are 40 px apart."""
    tokens, n = [], 0
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                agree = (agreement or {}).get(word, 1.0)
                tokens.append(
                    Token(f"t{n}", word, BBox(x, y, x + width, y + 22), agree, "unanimous")
                )
                n += 1
                x += width + 10
    return tokens


def run(tokens, settings=DMY, readability=None):
    return extract_fields(tokens, 800, 1200, settings, readability)


def test_grand_total_beats_total_and_due_date_is_not_the_date() -> None:
    x = run(
        page(
            [(20, "Invoice No: AB/2026/117")],
            [(20, "Invoice Date: 21 Oct 2026"), (400, "Due date: 20 Nov 2026")],
            [(20, "Consulting services"), (600, "1,000.00")],
            [(20, "Total"), (600, "1,000.00")],
            [(20, "Service charge"), (600, "50.00")],
            [(20, "Grand Total"), (600, "1,050.00")],
        )
    )
    f = x.fields
    assert (f["total"].value, f["total"].resolution) == (Decimal("1050.00"), "label_strength")
    assert f["date"].value == dt.date(2026, 10, 21)
    assert f["document_number"].value == "AB/2026/117"


def test_a_value_printed_below_its_label_is_found() -> None:
    x = run(
        page(
            [(20, "Receipt No"), (400, "Date")],
            [(20, "R-88231"), (400, "05.11.2026")],
            [(20, "Total")],
            [(30, "Rs. 1,23,456.78")],
        )
    )
    assert x.fields["document_number"].value == "R-88231"
    assert x.fields["date"].value == dt.date(2026, 11, 5)
    assert x.fields["total"].value == Decimal("123456.78")
    assert x.fields["total"].candidates[0].rule == "below_label"


def test_split_gst_gives_an_inferred_tax_that_is_never_auto_accepted() -> None:
    x = run(
        page(
            [(20, "Bill No: 4471"), (400, "Date: 14/10/2026")],
            [(20, "Masala tea"), (600, "100.00")],
            [(20, "Sub Total"), (600, "100.00")],
            [(20, "CGST 9%"), (600, "9.00")],
            [(20, "SGST 9%"), (600, "9.00")],
            [(20, "Grand Total"), (600, "118.00")],
        )
    )
    tax = x.fields["tax"]
    assert (tax.status, tax.value, tax.derived_from) == (
        Status.INFERRED,
        Decimal("18.00"),
        ("cgst", "sgst"),
    )
    outcomes = {v.rule: v.outcome for v in x.validation}
    assert outcomes["R-ARITH-002"] == "pass" and outcomes["R-TAX-002"] == "pass"
    assert outcomes["R-TAX-001"] == "pass"  # 9% + 9% = 18% of 100.00
    assert "inferred_value" in tax.review_reasons and x.decision.action == "human_review"


def test_a_total_that_contradicts_the_items_is_reported_not_corrected() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "Bread"), (600, "3.00")],
            [(20, "SUBTOTAL"), (600, "5.00")],
            [(20, "TOTAL"), (600, "8.00")],
        )
    )
    assert x.fields["total"].value == Decimal("8.00")  # as printed: never "fixed" to 5.00
    outcome = {v.rule: v for v in x.validation}["R-ARITH-002"]
    assert (outcome.outcome, outcome.observed, outcome.expected) == ("fail", "8.00", "5.00")
    assert x.decision.action == "human_review"


def test_two_different_totals_with_equal_labels_and_no_arithmetic_are_a_conflict() -> None:
    x = run(
        page(
            [(20, "Date: 14/10/2026")],
            [(20, "Total"), (600, "40.00")],
            [(20, "Total"), (600, "45.00")],
        )
    )
    total = x.fields["total"]
    assert (total.status, total.value) == (Status.CONFLICT, None)
    assert {c.value for c in total.candidates} == {Decimal("40.00"), Decimal("45.00")}
    assert "total:field_conflict" in x.decision.reasons


def test_arithmetic_chooses_between_conflicting_totals() -> None:
    x = run(
        page(
            [(20, "Date: 14/10/2026")],
            [(20, "Subtotal"), (600, "40.00")],
            [(20, "VAT 10%"), (600, "4.00")],
            [(20, "Total"), (600, "44.00")],
            [(20, "Total"), (600, "47.00")],  # e.g. a misread or a different total
        )
    )
    total = x.fields["total"]
    assert total.value == Decimal("44.00") and total.resolution.startswith("arithmetic:R-ARITH-002")


def test_a_below_search_never_takes_the_next_fields_value() -> None:
    """Found in E18: OCR dropped the subtotal's number, and the value below it belonged to VAT."""
    x = run(
        page(
            [(20, "Date: 14/10/2026")],
            [(20, "Subtotal")],
            [(20, "VAT 23%"), (600, "2,621.01")],
            [(20, "Total"), (600, "14,016.72")],
        )
    )
    assert x.fields["subtotal"].status == Status.MISSING
    assert x.fields["tax"].value == Decimal("2621.01")


def test_a_misread_rate_is_not_taken_as_the_tax() -> None:
    """Found in E18: "23%" read as "234". The decimal amount on the line is the tax."""
    x = run(page([(20, "Date: 14/10/2026")], [(20, "VAT 234"), (600, "276.00")]))
    assert x.fields["tax"].value == Decimal("276.00")


def test_no_total_label_means_no_total_even_if_a_big_number_is_at_the_bottom() -> None:
    x = run(page([(20, "Date: 14/10/2026")], [(20, "Bananas"), (600, "2.00")], [(600, "2.00")]))
    assert x.fields["total"].status == Status.MISSING
    assert "total:required_field_missing" in x.decision.reasons


def test_an_ambiguous_date_without_configuration_is_a_conflict() -> None:
    x = run(page([(20, "Date: 03/04/2026")], [(20, "Total"), (600, "1.00")]), settings=UNSET)
    date = x.fields["date"]
    assert date.status == Status.CONFLICT and date.value is None


def test_another_date_on_the_page_settles_the_order() -> None:
    """The only labelled date is ambiguous; an unlabelled delivery date (day 27 only fits
    day-first) proves this document writes day-first, so 03/04 is 3 April."""
    x = run(
        page(
            [(20, "Date: 03/04/2026")],
            [(20, "Delivery 27/04/2026")],
            [(20, "Total"), (600, "1.00")],
        ),
        settings=UNSET,
    )
    date = x.fields["date"]
    assert (date.status, date.value) == (Status.EXTRACTED, dt.date(2026, 4, 3))
    assert "date_order_from_document" in date.notes


def test_the_page_beats_the_configured_order() -> None:
    x = run(
        page(
            [(20, "Date: 03/04/2026")], [(20, "Delivery 04/27/2026")], [(20, "Total"), (600, "1")]
        ),
        settings=DMY,  # configured day-first, but this page proves month-first
    )
    assert x.fields["date"].value == dt.date(2026, 3, 4)


def test_uncertain_ocr_is_cleared_by_passing_arithmetic_but_not_without_it() -> None:
    doubtful = {"1,476.00": 0.5}
    lines = (
        [(20, "Date: 14/10/2026")],
        [(20, "Subtotal"), (600, "1,200.00")],
        [(20, "VAT 23%"), (600, "276.00")],
        [(20, "Total"), (600, "1,476.00")],
    )
    confirmed = run(page(*lines, agreement=doubtful))
    # Only `uncertain_ocr` is under test: this bare page has no type, so its domain (other_ocr)
    # has no proven confidence bar and every field also says low_field_confidence (ADR-0062).
    assert "uncertain_ocr" not in confirmed.fields["total"].review_reasons
    assert "R-ARITH-002" in confirmed.fields["total"].confirmed_by

    unconfirmed = run(page(lines[0], lines[3], agreement=doubtful))  # no subtotal, no tax
    assert "uncertain_ocr" in unconfirmed.fields["total"].review_reasons


def test_retake_from_the_photo_always_wins() -> None:
    retake = ReadabilityReport(Action.RETAKE_PHOTO, ("insufficient_resolution",), 6.0, 0, 0, ())
    x = run(page([(20, "Date: 14/10/2026")], [(20, "Total"), (600, "1.00")]), readability=retake)
    assert x.decision.action == "retake_photo"


@pytest.mark.parametrize("seed", range(300, 310))
def test_every_synthetic_receipt_is_read_exactly_and_accepted(seed: int) -> None:
    receipt = make_receipt(seed)
    x = extract_from_pdf(receipt.pdf, DMY)
    f, truth = x.fields, receipt.key_values
    assert str(f["total"].value) == truth["total"].replace(",", "")
    assert str(f["subtotal"].value) == truth["subtotal"].replace(",", "")
    assert str(f["tax"].value) == truth["tax"].replace(",", "")
    assert f["date"].value.strftime("%d/%m/%Y") == truth["date"]
    assert f["document_number"].value == truth["receipt_no"]
    assert f["supplier_name"].value == truth["supplier"]
    assert f["currency"].status == Status.MISSING  # the receipts print no currency
    assert f["due_date"].status == Status.MISSING
    assert all(v.outcome in ("pass", "not_applicable") for v in x.validation), x.validation
    assert x.decision.action == "accept", x.decision
    assert [(i.amount, i.quantity or 1) for i in x.line_items] == [
        (i.amount, i.quantity) for i in receipt.items
    ]
    assert x.line_items_status == "verified"


@pytest.mark.parametrize("seed", range(100, 110))
def test_every_synthetic_invoice_is_read_exactly_and_accepted(seed: int) -> None:
    invoice = make_invoice(seed)
    x = extract_from_pdf(invoice.pdf, DMY)
    f, truth = x.fields, invoice.key_values
    assert str(f["total"].value) == truth["total"].replace(",", "")
    assert f["date"].value.strftime("%d/%m/%Y") == truth["invoice_date"]  # not the due date
    assert f["document_number"].value == truth["invoice_number"]
    assert f["supplier_name"].value == truth["supplier"]
    assert f["currency"].value == "EUR"
    assert f["due_date"].value.strftime("%d/%m/%Y") == truth["due_date"]
    passed = {v.rule for v in x.validation if v.outcome == "pass"}
    assert {"R-DATE-002", "R-DATE-003"} <= passed  # "Net N" terms confirm the due date
    assert x.decision.action == "accept", x.decision
    assert [(i.description, i.quantity, i.unit_price, i.amount) for i in x.line_items] == [
        (i.description, i.quantity, i.unit_price, i.amount) for i in invoice.items
    ]
    assert x.line_items_status == "verified"


def test_an_injected_line_item_error_is_caught_and_blamed_on_the_items() -> None:
    receipt = make_receipt(301)
    runs = list(receipt.runs)
    # Change the first item's amount (the first run at x=160) by +1.00, as a misread would.
    i = next(k for k, r in enumerate(runs) if r.x == 160)
    wrong = Decimal(runs[i].text.replace(",", "")) + 1
    runs[i] = replace(runs[i], text=f"{wrong:,.2f}")
    from documind.synth.pdf import write_pdf

    pdf = write_pdf(runs, receipt.font, receipt.width_pt, receipt.height_pt)
    x = extract_from_pdf(pdf, DMY)
    failed = {v.rule for v in x.validation if v.outcome == "fail"}
    assert "R-ARITH-001" in failed
    # The subtotal is confirmed by total = subtotal and by the tax rate, so the failed sum is
    # blamed on the items, not the subtotal. By default (ADR-0025) unverified items still send
    # the document to review.
    assert x.line_items_status == "unverified"
    assert not x.fields["subtotal"].needs_review
    assert x.decision.action == "human_review"
    assert x.decision.reasons == ("line_items_unverified",)
    # Opting out: accepted on the confirmed header fields, the items never claimed right.
    lenient = extract_from_pdf(pdf, replace(DMY, line_items_required=False))
    assert lenient.decision.action == "accept", lenient.decision
    assert lenient.line_items_status == "unverified"


def test_a_printed_tax_rate_is_evidence_and_in_the_output() -> None:
    # Review page: "incl. VAT 9%" showed no box on "9%" and no rate.
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "SUBTOTAL"), (600, "10.90")],
            [(20, "incl. VAT 9%"), (600, "0.90")],
            [(20, "TOTAL"), (600, "10.90")],
        )
    )
    tax = x.to_dict()["fields"]["tax"]
    assert tax["rate"] == "9"
    assert [e["text"] for e in tax["evidence"] if e["role"] == "rate"] == ["9%"]
    assert "R-TAX-001" in x.fields["tax"].confirmed_by


@pytest.mark.parametrize("seed", range(300, 310))
def test_the_inline_quantity_receipt_layout_is_read_exactly(seed: int) -> None:
    receipt = make_receipt(seed, inline_quantities=True)
    assert receipt.items == make_receipt(seed).items  # same receipt, other layout
    x = extract_from_pdf(receipt.pdf, DMY)
    assert [(i.amount, i.quantity or 1) for i in x.line_items] == [
        (i.amount, i.quantity) for i in receipt.items
    ]
    assert x.line_items_status == "verified" and x.decision.action == "accept"
