"""Supplier name, currency and due date (docs/PHASE1_COMPLETION_DESIGN.md, section 1), on hand-
built pages with layouts the synthetic generators never print."""

import datetime as dt
from dataclasses import replace

from documind.domain.geometry import BBox
from documind.extraction.extract import FIELD_ORDER, ExtractionSettings, extract_fields
from documind.extraction.model import Status
from documind.extraction.tokens import Token

DMY = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def page(*lines, heights: dict[int, float] | None = None, agreement=None) -> list[Token]:
    """Each line is [(x, "words"), ...]; lines 40 px apart (60 for a taller line)."""
    tokens, y = [], 40.0
    for row, line in enumerate(lines):
        height = (heights or {}).get(row, 22.0)
        for x, text in line:
            for word in text.split():
                width = 0.55 * height * len(word)
                agree = (agreement or {}).get(word, 1.0)
                tokens.append(
                    Token(
                        f"t{len(tokens)}",
                        word,
                        BBox(x, y, x + width, y + height),
                        agree,
                        "unanimous",
                    )
                )
                x += width + 10
        y += height + 18
    return tokens


def run(tokens):
    return extract_fields(tokens, 1000, 1400, DMY)


def test_the_tallest_header_line_is_the_supplier_not_the_title_or_address() -> None:
    x = run(
        page(
            [(20, "TAX INVOICE")],
            [(20, "Sharma Electricals Pvt Ltd")],
            [(20, "14 MG Road, Pune")],
            [(20, "Invoice No: SE/2026/118"), (600, "Date: 05/10/2026")],
            [(20, "Total"), (600, "1,180.00")],
            heights={0: 40.0, 1: 30.0},
        )
    )
    f = x.fields["supplier_name"]
    assert f.value == "Sharma Electricals Pvt Ltd"
    assert f.resolution == "header_block" and "chosen_by_layout" in f.notes


def test_a_supplier_label_beats_the_layout_rule() -> None:
    x = run(
        page(
            [(20, "Big Brand Mall")],
            [(20, "Sold by: Lakshmi Traders")],
            [(20, "Invoice No: 77"), (600, "Date: 05/10/2026")],
            [(20, "Total"), (600, "10.00")],
            heights={0: 40.0},
        )
    )
    assert x.fields["supplier_name"].value == "Lakshmi Traders"
    assert x.fields["supplier_name"].resolution == "label"


def test_from_without_a_colon_is_not_a_supplier_label() -> None:
    x = run(page([(20, "Open from 9 to 5")], [(20, "Date: 05/10/2026")], [(20, "Total 1.00")]))
    assert x.fields["supplier_name"].value == "Open from 9 to 5"
    # Found by layout, not as a label. (This narrow page is routed as a receipt: ADR-0055.)
    assert x.fields["supplier_name"].resolution != "label"


def test_an_uncertain_supplier_name_is_always_reviewed() -> None:
    x = run(
        page(
            [(20, "Nortwind Paper Co")],
            [(20, "Date: 05/10/2026")],
            [(20, "Total"), (600, "10.00")],
            agreement={"Nortwind": 0.43},
        )
    )
    assert "uncertain_ocr" in x.fields["supplier_name"].review_reasons
    assert x.decision.action == "human_review"


def test_one_printed_currency_is_extracted_with_every_place_as_evidence() -> None:
    x = run(
        page(
            [(20, "Date: 05/10/2026")],
            [(20, "Subtotal"), (600, "₹1,000.00")],
            [(20, "Total"), (560, "INR 1,000.00")],
        )
    )
    f = x.fields["currency"]
    assert (f.value, f.status) == ("INR", Status.EXTRACTED)
    assert len(f.evidence) == 2


def test_two_currencies_are_a_conflict_and_a_dollar_alone_is_unknown() -> None:
    both = run(page([(20, "Date: 05/10/2026")], [(20, "Total"), (560, "USD 12.00 (INR 1,000)")]))
    assert both.fields["currency"].status == Status.CONFLICT
    dollar = run(page([(20, "Date: 05/10/2026")], [(20, "Total"), (600, "$12.00")]))
    f = dollar.fields["currency"]
    assert f.status == Status.MISSING and "currency_symbol_ambiguous" in f.notes


def test_a_due_date_before_the_date_fails() -> None:
    x = run(
        page(
            [(20, "Date: 05/10/2026")],
            [(20, "Due date: 01/10/2026")],
            [(20, "Total"), (600, "10.00")],
        )
    )
    rule = {v.rule: v for v in x.validation}["R-DATE-002"]
    assert rule.outcome == "fail"
    assert x.decision.action == "human_review"


def test_net_terms_check_the_due_date_but_never_create_one() -> None:
    wrong = run(
        page(
            [(20, "Date: 05/10/2026")],
            [(20, "Payment due 10/11/2026")],
            [(20, "Terms: Net 30")],
            [(20, "Total"), (600, "10.00")],
        )
    )
    rule = {v.rule: v for v in wrong.validation}["R-DATE-003"]
    assert (rule.outcome, rule.expected) == ("fail", "2026-11-04")
    assert wrong.fields["due_date"].value == dt.date(2026, 11, 10)  # as printed, not "fixed"
    absent = run(page([(20, "Date: 05/10/2026")], [(20, "Net 30")], [(20, "Total 10.00")]))
    assert absent.fields["due_date"].status == Status.MISSING


def test_every_field_has_a_status_and_evidence_or_is_missing() -> None:
    # Phase 1.4 exit criterion, on a page that has almost nothing.
    x = run(page([(20, "Total"), (600, "10.00")]))
    assert tuple(x.fields) == FIELD_ORDER
    for f in x.fields.values():
        assert f.status in Status
        assert f.evidence or f.status == Status.MISSING, f
    out = x.to_dict()["fields"]
    assert set(out) == set(FIELD_ORDER)


def test_a_misread_label_does_not_extend_the_supplier_name() -> None:
    # bench-v0 dev, inv-scan-1013: "Invoice" read as "Invotee", so no label stopped the name.
    x = run(
        page(
            [(20, "ACME Office Supplies Ltd"), (600, "Invotee No: INV-2024-6299")],
            [(600, "Date: 05/10/2026")],
            [(20, "Total"), (600, "10.00")],
        )
    )
    assert x.fields["supplier_name"].value == "ACME Office Supplies Ltd"


def test_text_no_rule_can_confirm_needs_every_ocr_view_to_agree() -> None:
    # bench-v0 dev, inv-scan-1015: "Biuebird" (agreement 0.8) was accepted for "Bluebird".
    x = run(
        page(
            [(20, "Biuebird Stationers")],
            [(20, "Invoice No: INV-7"), (600, "Date: 05/10/2026")],
            [(20, "Total"), (600, "10.00")],
            agreement={"Biuebird": 0.8, "INV-7": 0.8},
        )
    )
    assert "uncertain_ocr" in x.fields["supplier_name"].review_reasons
    assert "uncertain_ocr" in x.fields["document_number"].review_reasons
    assert "uncertain_ocr" not in x.fields["date"].review_reasons  # 1.0, money/dates unchanged


def test_a_document_number_read_by_ocr_always_goes_to_review() -> None:
    # ADR-0026: every OCR view can agree on a wrong number ("INV-2026-58457" for "...5857").
    tokens = page(
        [(20, "Invoice No: INV-2026-5857"), (600, "Date: 05/10/2026")],
        [(20, "Total"), (600, "10.00")],
    )
    x = run(tokens)
    assert "ocr_document_number_unchecked" in x.fields["document_number"].review_reasons
    assert x.decision.action == "human_review"
    lenient = extract_fields(tokens, 1000, 1400, replace(DMY, review_ocr_document_number=False))
    assert not lenient.fields["document_number"].review_reasons
    text_layer = [replace(t, method="text_layer") for t in tokens]
    assert not run(text_layer).fields["document_number"].review_reasons  # exact: no review


def test_a_missing_document_number_sends_the_document_to_review() -> None:
    # ADR-0027: bench-v0 dev scan inv-scan-1013 was accepted with no number ("Invotee No:").
    x = run(page([(20, "Date: 05/10/2026")], [(20, "Total"), (600, "10.00")]))
    assert "required_field_missing" in x.fields["document_number"].review_reasons
    assert x.decision.action == "human_review"
    rule = {v.rule: v for v in x.validation}["R-REQ-001"]
    assert rule.fields == ("document_number",)  # only the absent field is blamed
    assert "failed:R-REQ-001" not in x.fields["total"].review_reasons


def test_a_name_with_contact_lines_under_it_is_the_supplier_even_below_the_date() -> None:
    # FATURA dev, template 18: the seller block comes after the date lines (fix 4)
    x = run(
        page(
            [(20, "INVOICE")],
            [(20, "Invoice No: INV/14-11/180")],
            [(20, "Date: 21/04/2027")],
            [(20, "Montgomery, Harrison and Vaughan")],
            [(20, "Address:840 Anderson Locks")],
            [(20, "Email:info@example.com")],
            [(20, "Total"), (600, "237.83")],
        )
    )
    f = x.fields["supplier_name"]
    assert f.value == "Montgomery, Harrison and Vaughan" and "contact_below" in f.notes


def test_key_value_lines_and_a_title_with_a_label_are_not_the_supplier() -> None:
    x = run(
        page(
            [(20, "COMMERCIAL INVOICE")],
            [(20, "Buyer :Russell King")],
            [(20, "Phillips, Thomas and Malone")],
            [(20, "425 Jason Junction")],
            [(20, "Invoice No: INV-41566815"), (600, "Date: 05/10/2026")],
            [(20, "Total"), (600, "1,180.00")],
        )
    )
    assert x.fields["supplier_name"].value == "Phillips, Thomas and Malone"


# ADR-0078: the header patterns behind 125 of 164 wrong supplier names on FATURA train.
TOTAL = [(20, "Total"), (600, "10.00")]


def supplier(*lines, heights=None) -> str | None:
    return run(page(*lines, TOTAL, heights=heights)).fields["supplier_name"].value


def test_a_tall_logo_does_not_win_over_the_name_with_contact_lines() -> None:
    assert (
        supplier(
            [(30, "R R")],
            [(600, "Invoice number 2888-478")],
            [(20, "Murphy-Gallegos")],
            [(20, "Address:045 David Walk")],
            heights={0: 90.0},
        )
        == "Murphy-Gallegos"
    )


def test_a_logo_of_two_letters_in_the_sellers_column_loses_to_the_name() -> None:
    assert (
        supplier(
            [(600, "Invoice Date: 25-Jun-1999")],
            [(25, "VW")],
            [(20, "Barnes, Garcia and Martin")],
            [(20, "Address:13868 Michael Wall")],
            heights={1: 60.0},
        )
        == "Barnes, Garcia and Martin"
    )


def test_a_name_followed_by_its_address_on_the_same_line() -> None:
    assert (
        supplier(
            [(20, "COMMERCIAL INVOICE")],
            [(20, "Fernandez PLC"), (400, "Address:2942 Gary Village")],
            [(120, "AIGA"), (400, "New Yolandaland, IL 18166 US")],
            [(300, "Date: 27-Jun-1996")],
        )
        == "Fernandez PLC"
    )


def test_the_block_under_bill_to_is_the_buyer_and_the_other_column_the_seller() -> None:
    assert (
        supplier(
            [(20, "Invoice number 9Y7M1d-553")],
            [(20, "BILL_TO:")],
            [(20, "Rhonda Cruz"), (700, "Morton-Leach")],
            [(20, "401 Shelby Knoll")],
            [(20, "Youngside, FL 38785 US")],
            [(20, "Tel:+(739)452-1458"), (550, "Address:98324 Espinoza View")],
        )
        == "Morton-Leach"
    )


def test_a_table_header_with_numbers_under_it_is_not_a_second_column_name() -> None:
    assert (
        supplier(
            [(20, "Northwind Paper Co")],
            [(20, "Description"), (600, "Qty")],
            [(20, "Copy paper"), (600, "12 boxes")],
        )
        == "Northwind Paper Co"
    )


def test_bill_to_address_is_a_label_not_a_name_with_its_address() -> None:
    """The Amazon Web Services sample of invoice2data: "Bill to" became the supplier."""
    assert (
        supplier(
            [(20, "Amazon Web Services Invoice")],
            [(20, "Account number:")],
            [(20, "Invoice Number: 42183017"), (600, "Invoice Date: August 3 2014")],
            [(20, "Bill to Address:")],
            [(20, "ATTN: iViveLabs Limited")],
            [(20, "93B Sai Yu Chung")],
        )
        == "Amazon Web Services"
    )
