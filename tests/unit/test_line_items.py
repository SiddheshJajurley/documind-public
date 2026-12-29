"""Line items: robust line grouping, unreadable rows, split amounts, implied quantities, and who
gets blamed when the items do not add up (docs/LINE_ITEMS_DESIGN.md). Each failure here was
seen in E19 on real OCR output."""

import datetime as dt
from decimal import Decimal

import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token, group_lines

DMY = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def page(*lines: list[tuple[float, str]]) -> list[Token]:
    """As in test_extraction: each line is [(x, "words"), ...], lines 40 px apart."""
    tokens = []
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                tokens.append(token(word, x, y, x + width, y + 22))
                x += width + 10
    return tokens


def run(tokens, settings=DMY):
    return extract_fields(tokens, 1000, 1400, settings)


def token(text: str, x0: float, y0: float, x1: float, y1: float) -> Token:
    return Token(f"{text}@{x0},{y0}", text, BBox(x0, y0, x1, y1), 1.0, "unanimous")


def test_a_tall_misread_token_does_not_glue_rows_together() -> None:
    # E19, invoice 102: a garbage "quantity" token seven rows tall merged three item rows.
    rows = [
        token(word, x, y, x + 60, y + 20)
        for y in (100, 140, 180)
        for word, x in ((f"item{y}", 10), (f"{y}.00", 400))
    ]
    tall = token("&N", 250, 125, 265, 195)  # overlaps the middle row most
    lines = group_lines([*rows, tall])
    assert [ln.text for ln in lines] == ["item100 100.00", "item140 &N 140.00", "item180 180.00"]


def test_a_big_title_still_forms_its_own_line() -> None:
    lines = group_lines([token("INVOICE", 10, 10, 200, 60), token("Date:", 10, 100, 60, 120)])
    assert [ln.text for ln in lines] == ["INVOICE", "Date:"]


def test_a_row_without_a_readable_amount_makes_the_items_incomplete() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "Bread"), (600, "#~")],
            [(20, "Milk"), (600, "1.50")],
            [(20, "SUBTOTAL"), (600, "6.50")],
            [(20, "TOTAL"), (600, "6.50")],
        )
    )
    assert [i.amount for i in x.line_items] == [Decimal("2.00"), None, Decimal("1.50")]
    assert "amount_unreadable" in x.line_items[1].notes
    r001 = {v.rule: v for v in x.validation}["R-ARITH-001"]
    assert r001.outcome == "unable_to_evaluate"  # never "2.00 + 1.50 = 3.50, fail"
    assert x.line_items_status == "unverified"


def test_lines_before_the_first_item_are_not_unreadable_rows() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Cashier Anna, till three")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "SUBTOTAL"), (600, "2.00")],
            [(20, "TOTAL"), (600, "2.00")],
        )
    )
    assert [i.description for i in x.line_items] == ["Bananas"]
    assert x.line_items_status == "verified"


def test_an_amount_split_at_the_decimal_point_is_joined_and_flagged() -> None:
    # OCR read "592.96" as "592" "96".
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Markers"), (588, "592"), (640, "96")],
            [(20, "Toner"), (600, "100.00")],
            [(20, "SUBTOTAL"), (600, "692.96")],
            [(20, "TOTAL"), (600, "692.96")],
        )
    )
    first = x.line_items[0]
    assert (first.description, first.amount) == ("Markers", Decimal("592.96"))
    assert "decimal_point_from_gap" in first.notes
    assert x.line_items_status == "verified"  # trusted because the sum confirms it


def test_far_apart_numbers_are_not_joined() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Pens pack of"), (200, "12"), (600, "96")],
            [(20, "SUBTOTAL"), (600, "96")],
            [(20, "TOTAL"), (600, "96")],
        )
    )
    assert x.line_items[0].amount == Decimal("96")


def test_an_unreadable_quantity_is_implied_when_amount_over_price_is_whole() -> None:
    header = [(20, "Description"), (300, "Qty"), (400, "Unit price"), (600, "Amount")]
    x = run(
        page(
            [(20, "Invoice No: INV-1"), (400, "Date: 14/10/2026")],
            header,
            [(20, "Toner"), (300, "&N"), (400, "481.89"), (600, "4,337.01")],
            [(20, "Paper"), (300, "wo"), (400, "87.55"), (600, "25.30")],  # "525.30"
            [(400, "Subtotal"), (600, "4,862.31")],
            [(400, "Total"), (600, "4,862.31")],
        )
    )
    toner, paper = x.line_items
    assert (toner.quantity, toner.quantity_inferred) == (Decimal(9), True)
    assert "quantity_inferred" in toner.notes
    assert paper.quantity is None and "amount_not_multiple_of_unit_price" in paper.notes
    assert not any(v.rule == "R-ARITH-003" for v in x.validation)  # nothing read to check
    assert x.line_items_status == "unverified"


def test_a_currency_sign_on_one_row_only_is_flagged() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "Bread"), (600, "$25.30")],  # "525.30" with the 5 read as "$"
            [(20, "SUBTOTAL"), (600, "527.30")],
            [(20, "TOTAL"), (600, "527.30")],
        )
    )
    assert "unexpected_currency_symbol" in x.line_items[1].notes
    assert x.line_items_status == "unverified"


def test_a_failed_item_sum_flags_an_unconfirmed_subtotal() -> None:
    # No total or tax to confirm the subtotal: the failed sum might be the subtotal's fault.
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "Bread"), (600, "3.00")],
            [(20, "SUBTOTAL"), (600, "9.00")],
        )
    )
    assert "failed:R-ARITH-001" in x.fields["subtotal"].review_reasons
    assert x.decision.action == "human_review"


def test_serialized_output_has_the_item_status_and_notes() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "SUBTOTAL"), (600, "2.00")],
            [(20, "TOTAL"), (600, "2.00")],
        )
    )
    out = x.to_dict()
    assert out["schema_id"] == "receipt/1.3.0"  # "Receipt: 101" routes it as a receipt
    assert out["line_items_status"] == "verified"
    assert out["line_items"][0]["notes"] == []
    assert out["line_items"][0]["quantity_inferred"] is False


def test_a_document_without_items_is_not_blocked_by_the_item_requirement() -> None:
    # ADR-0025 sends *unverified* items to review; a receipt that prints only a total has none.
    x = run(
        page([(20, "Receipt: 101"), (400, "Date: 14/10/2026")], [(20, "TOTAL"), (600, "40.00")])
    )
    assert x.settings.line_items_required and x.line_items_status == "absent"
    # The only reason left is the OCR'd receipt number, always reviewed (ADR-0026), besides
    # low_field_confidence: OCR'd receipts have no proven confidence bar yet (ADR-0062).
    reasons = tuple(r for r in x.decision.reasons if not r.endswith(":low_field_confidence"))
    assert reasons == ("document_number:ocr_document_number_unchecked",), x.decision


def test_every_word_of_a_row_is_evidence_with_its_role() -> None:
    # The review page highlights the whole row: "Rice 1kg" and its amount, and the "2 x" line.
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Rice 1kg"), (600, "9.54")],
            [(40, "2 x 4.77")],
            [(20, "Bread"), (600, "1.00")],
            [(20, "SUBTOTAL"), (600, "10.54")],
            [(20, "TOTAL"), (600, "10.54")],
        )
    )
    rice = x.to_dict()["line_items"][0]
    roles = [(e["text"], e["role"]) for e in rice["evidence"]]
    assert roles == [
        ("Rice", "description"),
        ("1kg", "description"),
        ("9.54", "amount"),
        ("2", "quantity_line"),
        ("x", "quantity_line"),
        ("4.77", "quantity_line"),
    ]
    assert all(set(e["bbox"]) == {"x0", "y0", "x1", "y1"} for e in rice["evidence"])
    assert rice["line"] == x.line_items[0].line_index


def receipt_with(*middle):
    """A receipt with three plain items around the given lines (amount column at x = 600)."""
    return page(
        [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
        [(20, "Bananas"), (600, "2.00")],
        *middle,
        [(20, "Bread"), (600, "3.00")],
        [(20, "Milk"), (600, "1.50")],
    )


def test_a_garbled_quantity_line_is_repaired_when_the_amount_confirms_it() -> None:
    # Photo rcp-photo-1100: "2 x 20.50" read as "2 x.20:.50".
    x = run(receipt_with([(20, "Paper towels"), (600, "41.00")], [(40, "2 x.20:.50")]))
    towels = next(i for i in x.line_items if i.description == "Paper towels")
    assert (towels.quantity, towels.unit_price) == (Decimal(2), Decimal("20.50"))
    assert "quantity_line_repaired" in towels.notes and not towels.quantity_inferred
    assert any(e.role == "quantity_line" and e.text == "x.20:.50" for e in towels.evidence)


def test_a_misread_quantity_line_is_not_a_phantom_item() -> None:
    # Photo rcp-photo-1100: "3 x 24.73" read as "Box 24073", which became an item of 24,073.
    x = run(receipt_with([(20, "Dish soap"), (600, "74.19")], [(40, "Box 24073")]))
    assert [i.description for i in x.line_items] == ["Bananas", "Dish soap", "Bread", "Milk"]
    soap = x.line_items[1]
    assert (soap.quantity, soap.unit_price, soap.quantity_inferred) == (3, Decimal("24.73"), True)
    assert {e.text for e in soap.evidence if e.role == "quantity_line"} == {"Box", "24073"}


def test_a_quantity_line_with_a_misread_x_is_repaired() -> None:
    x = run(receipt_with([(20, "Tea bags"), (600, "37.14")], [(40, "3) 12.38")]))
    tea = x.line_items[1]
    assert (tea.quantity, tea.unit_price) == (3, Decimal("12.38"))


def test_a_unit_price_without_its_decimal_point_is_repaired_not_taken() -> None:
    # "2 x 39" for 2 x 3.91: taken as read, it showed a unit price of 39.
    x = run(receipt_with([(20, "Light bulb"), (600, "7.82")], [(40, "2 x 391")]))
    bulb = x.line_items[1]
    assert (bulb.quantity, bulb.unit_price) == (2, Decimal("3.91"))


def test_a_quantity_line_nothing_confirms_is_kept_as_evidence_only() -> None:
    # Blur read "3 x 12.38" as "3 = 22.38": 3 x 22.38 is not the item's 37.14.
    x = run(receipt_with([(20, "Tea bags"), (600, "37.14")], [(40, "3 = 22.38")]))
    tea = x.line_items[1]
    assert tea.quantity is None and tea.unit_price is None
    assert "quantity_line_unreadable" in tea.notes
    assert any(e.role == "quantity_line" for e in tea.evidence)


def test_a_label_with_a_stray_mark_is_still_a_label() -> None:
    # "�SUBTOTAL 448.47" was taken as an item, not the subtotal.
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Bananas"), (600, "2.00")],
            [(20, "�SUBTOTAL"), (600, "2.00")],
            [(20, "TOTAL"), (600, "2.00")],
        )
    )
    assert x.fields["subtotal"].value == Decimal("2.00")
    assert [i.description for i in x.line_items] == ["Bananas"]


def test_an_amount_without_its_decimal_point_is_suspect() -> None:
    # Photo rcp-photo-1100: "11.01" read as "1101" while every other row has cents.
    x = run(receipt_with([(20, "Olive oil 500ml"), (600, "1101")]))
    olive = x.line_items[1]
    assert "amount_no_decimal_point" in olive.notes
    assert x.line_items_status == "unverified"


def test_whole_amounts_are_not_suspect_when_the_receipt_prints_no_cents() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Chai"), (600, "20")],
            [(20, "Samosa"), (600, "15")],
            [(20, "TOTAL"), (600, "35")],
        )
    )
    assert not any("amount_no_decimal_point" in i.notes for i in x.line_items)


def test_a_one_cent_misread_is_not_verified() -> None:
    # E21, photo rcp-photo-1107: "12.71" read as "12.72"; with a 1-cent tolerance the sum
    # 322.39 "matched" 322.38 and the items were marked verified.
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Oat biscuits"), (600, "12.72")],
            [(20, "Milk"), (600, "1.50")],
            [(20, "SUBTOTAL"), (600, "14.21")],
            [(20, "TOTAL"), (600, "14.21")],
        )
    )
    r001 = {v.rule: v for v in x.validation}["R-ARITH-001"]
    assert r001.outcome == "fail" and x.line_items_status == "unverified"


def test_a_total_one_cent_off_is_not_confirmed() -> None:
    x = run(
        page(
            [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
            [(20, "Subtotal"), (600, "10.00")],
            [(20, "Tax"), (600, "1.00")],
            [(20, "Total"), (600, "11.01")],
        )
    )
    assert {v.rule: v for v in x.validation}["R-ARITH-002"].outcome == "fail"
    assert "R-ARITH-002" not in x.fields["total"].confirmed_by


@pytest.mark.parametrize("inline", ["Bananas 2 x 1.20", "Bananas 2x1.20", "Bananas 2 @ 1.20"])
def test_a_quantity_on_the_item_line_is_read_and_leaves_the_description(inline: str) -> None:
    x = run(receipt_with([(20, inline), (600, "2.40")]))
    bananas = x.line_items[1]
    assert (bananas.description, bananas.quantity, bananas.unit_price) == (
        "Bananas",
        Decimal(2),
        Decimal("1.20"),
    )
    assert "quantity_on_item_line" in bananas.notes
    assert {e.role for e in bananas.evidence} >= {"description", "quantity", "amount"}


def test_a_row_starting_with_a_quantity_is_still_an_item() -> None:
    # "2 x Bananas 2.40" was swallowed as a quantity line, and the item vanished.
    x = run(receipt_with([(20, "2 x Bananas"), (600, "2.40")]))
    assert [i.description for i in x.line_items] == ["Bananas", "2 x Bananas", "Bread", "Milk"]
    assert x.line_items[1].amount == Decimal("2.40")


@pytest.mark.parametrize("name", ["Eggs x12", "Mineral water 6x", "Bananas 3 x 1.20"])
def test_a_pack_size_or_an_unconfirmed_quantity_stays_in_the_description(name: str) -> None:
    x = run(receipt_with([(20, name), (600, "2.40")]))
    row = x.line_items[1]
    assert (row.description, row.quantity) == (name, None)
