"""The four bench-real dev fixes (ADR-0046): images that are scans, a currency with no cents, three
label spellings, and nothing else changing."""

import numpy as np
import pytest

from documind.domain.geometry import BBox, Homography
from documind.extraction.labels import find_labels
from documind.extraction.tokens import Token, group_lines
from documind.imaging.document import Rectified
from documind.normalize.amounts import AMOUNT_LOCALE, parse_amount
from documind.pipeline.photo import _enlarged, looks_scanned


def test_a_plain_paper_border_is_a_scan_and_a_background_is_a_photo() -> None:
    page = np.full((800, 600), 250, np.uint8)
    page[200:400, 100:500] = 20  # text in the middle
    assert looks_scanned(page)
    page[:12, 300:340] = 40  # a logo touching the top edge: still mostly paper
    assert looks_scanned(page)
    photo = np.full((800, 600), 90, np.uint8)  # a table around the receipt
    photo[100:700, 150:450] = 245
    assert not looks_scanned(photo)


def test_enlarging_a_scan_keeps_boxes_mapped_to_the_original() -> None:
    flat = Rectified(np.zeros((100, 80), np.uint8), Homography(np.eye(3)), None)
    big = _enlarged(flat, 2.5)
    assert big.image.shape == (250, 200)
    x, y, w = big.to_source.matrix @ np.array([100.0, 50.0, 1.0])
    assert (x / w, y / w) == pytest.approx((40.0, 20.0))


@pytest.mark.parametrize(
    ("text", "value"),
    [("20.000", "20000"), ("45,500", "45500"), ("45.500,00", "45500"), ("1.234.567", "1234567"),
     ("(5,000)", "-5000"), ("61,5", None), ("12.30", None), ("20.00", "20")],
)  # fmt: skip
def test_a_currency_without_cents(text, value) -> None:
    parsed = parse_amount(text, "none")
    assert (None if parsed is None else str(parsed.value)) == value


def test_the_locale_reaches_parsers_called_without_a_hint() -> None:
    assert parse_amount("61,5").value == pytest.approx(61.5)  # default: a decimal comma
    token = AMOUNT_LOCALE.set("none")
    try:
        assert parse_amount("61,5") is None
        assert str(parse_amount("20.000").value) == "20000"
    finally:
        AMOUNT_LOCALE.reset(token)
    assert parse_amount("61,5") is not None  # reset after the extraction


def _line(text: str):
    tokens, x = [], 0.0
    for k, word in enumerate(text.split()):
        tokens.append(Token(f"t{k}", word, BBox(x, 0, x + 10 * len(word), 12), 1.0, "text_layer"))
        x += 10 * len(word) + 6
    return group_lines(tokens)[0]


@pytest.mark.parametrize(
    ("text", "field"),
    [("SUB_TOTAL : 885.25 USD", "subtotal"), ("TAX:VAT (3.22%): 28.51 USD", "tax"),
     ("BALANCE DUE : 677.33 USD", "total")],
)  # fmt: skip
def test_fatura_label_spellings(text, field) -> None:
    assert [m.field for m in find_labels(_line(text))][:1] == [field]


def test_a_time_or_code_is_not_split_into_words() -> None:
    # Only a mark between letters is a space: "10:30" and "INV_2024" stay as they are.
    assert find_labels(_line("Time 10:30 Ref INV_2024")) == []


def test_a_scanned_image_is_read_without_an_outline() -> None:
    # The bug found on FATURA: a scan skips the outline search, and nothing may then ask the
    # missing outline about competing regions.
    from documind.ocr.base import OcrWord
    from documind.pipeline.photo import read_photo

    class Blank:
        def recognize_batch(self, images, *args, **kwargs):
            return [[] for _ in images]

    page = np.full((800, 600), 250, np.uint8)
    result = read_photo(page, Blank())
    assert result.scanned and result.rectified.region is None
    assert "document_outline_not_found" not in result.readability.reasons
    assert OcrWord  # the engine protocol's word type exists


@pytest.mark.parametrize(
    ("text", "amount", "expected"),
    [("2x: 9555", "19.10", ("2", "9.55")),  # photo-7315: the point read as a "5"
     ("2 x 24073", "49.46", ("2", "24.73")),  # the point read as a "0" (as before)
     ("2x: 9555", "19.11", None)],  # no exact fit: nothing is guessed
)  # fmt: skip
def test_a_decimal_point_read_as_any_digit_is_repaired_only_on_an_exact_fit(
    text, amount, expected
) -> None:
    from decimal import Decimal

    from documind.extraction.line_items import _repair_quantity_line

    got = _repair_quantity_line(text, Decimal(amount))
    assert (None if got is None else (str(got[0]), str(got[1]))) == expected


def test_cut_off_needs_text_at_the_frame_edge() -> None:
    from types import SimpleNamespace

    from documind.pipeline.photo import text_at_edge

    flat = Rectified(np.zeros((100, 100), np.uint8), Homography(np.eye(3)), None)

    def words(*boxes):
        return [SimpleNamespace(box=BBox(*b)) for b in boxes]

    shape = (1000, 800)
    assert not text_at_edge(words((100, 100, 300, 130), (100, 800, 700, 830)), flat, shape)
    assert text_at_edge(words((100, 100, 300, 130), (100, 990, 300, 1000)), flat, shape)  # bottom
    assert text_at_edge(words((0, 400, 120, 430)), flat, shape)  # a word starting at the left edge


def test_a_receipt_end_on_the_frame_needs_a_blank_margin() -> None:
    from types import SimpleNamespace

    from documind.pipeline.photo import end_cut

    # The flat (upright) receipt is the whole photo: its top and bottom lie on the frame.
    flat = Rectified(np.zeros((1000, 400), np.uint8), Homography(np.eye(3)), None)

    def lines(*ys):
        return [SimpleNamespace(box=BBox(40, y, 300, y + 20)) for y in ys]

    shape = (1000, 400)
    assert end_cut(lines(10, 60, 900), flat, shape)  # text 10 px from the top: lines may be lost
    assert end_cut(lines(100, 500, 975), flat, shape)  # bottom
    assert not end_cut(lines(100, 500, 900), flat, shape)  # blank paper at both ends


def _receipt(lines: list[str]):
    toks, y = [], 0.0
    for line in lines:
        x = 0.0
        for k, word in enumerate(line.split()):
            toks.append(
                Token(f"t{y}-{k}", word, BBox(x, y, x + 10 * len(word), y + 12), 1.0, "text_layer")
            )
            x += 10 * len(word) + (40 if k == 0 else 6)
        y += 30
    return toks


def test_split_thousands_are_joined_only_without_cents_and_only_confirmed() -> None:
    import datetime as dt

    from documind.extraction.extract import ExtractionSettings, extract_fields

    lines = ["Receipt 0042", "Date 12/03/2026", "SUBTOTAL 20.000", "TOTAL 20 000"]
    whole = ExtractionSettings(date_order="DMY", decimal_hint="none", today=dt.date(2026, 12, 31))
    x = extract_fields(_receipt(lines), 600, 300, whole)
    total = x.fields["total"]
    assert str(total.value) == "20000" and "thousands_joined" in total.notes
    assert "amount_format_uncertain" not in total.review_reasons  # subtotal confirms it
    alone = extract_fields(_receipt(["Receipt 0042", "TOTAL 20 000"]), 600, 300, whole)
    assert "amount_format_uncertain" in alone.fields["total"].review_reasons  # nothing confirms
    cents = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    assert str(extract_fields(_receipt(lines), 600, 300, cents).fields["total"].value) != "20000"


def test_a_service_charge_line_adjusts_the_total_and_an_item_word_does_not() -> None:
    import datetime as dt

    from documind.extraction.extract import ExtractionSettings, extract_fields

    settings = ExtractionSettings(
        date_order="DMY", decimal_hint="none", today=dt.date(2026, 12, 31)
    )
    lines = [
        "Receipt 0042",
        "Date 12/03/2026",
        "Subtotal 100.000",
        "Service charge 5.000",
        "Tax 10.500",
        "Total 115.500",
    ]
    x = extract_fields(_receipt(lines), 600, 300, settings)
    rule = next(r for r in x.validation if r.rule == "R-ARITH-002")
    assert rule.outcome == "pass" and "service charge" in rule.message
    assert "R-ARITH-002" in x.fields["total"].confirmed_by
    # "service" inside an item name, and a header with no amount, are not adjustments
    items = ["Receipt 0042", "Date 12/03/2026", "Laser printer service visit 50.000",
             "Subtotal 50.000", "Total 50.000"]  # fmt: skip
    y = extract_fields(_receipt(items), 600, 300, settings)
    assert [i.description for i in y.line_items] == ["Laser printer service visit"]
    assert next(r for r in y.validation if r.rule == "R-ARITH-002").outcome == "pass"


@pytest.mark.parametrize(
    ("text", "field"),
    [("PB1 10% 5.000", "tax"), ("Kembali 2.000", None), ("Amount due 4,829.46", "total"),
     ("Diskon 3.000", "discount")],
)  # fmt: skip
def test_labels_learned_from_cord_train_are_read(text, field) -> None:
    # src/documind/lexicon/labels_learned.json, built by scripts/build_lexicon.py
    from documind.extraction.labels import LEARNED

    assert LEARNED  # the learned file ships with the package
    assert [m.field for m in find_labels(_line(text))][:1] == ([field] if field else [])


def test_a_learned_label_needs_an_amount_on_its_line() -> None:
    # "debit" is a card payment on receipts; a debit note's title is not one
    assert find_labels(_line("Debit 50.000"))[0].field == "amount_paid"
    assert find_labels(_line("Debit Note No: DN-4000")) == []
    assert find_labels(_line("DEBIT NOTE")) == []
