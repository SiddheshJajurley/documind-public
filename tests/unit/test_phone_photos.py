"""Phone photos of receipts (docs/PHONE_PHOTO_FIXES_DESIGN.md, ADR-0054 to ADR-0057): dates with a
glued or no label, receipts routed by their narrow text, cut photos whose figures are all there,
and the shop's name above its contact lines. Hand-built pages."""

import datetime as dt

from documind.domain.geometry import BBox
from documind.extraction.doctype import NARROW_TEXT_CHARS, classify, text_width_chars
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.model import Status
from documind.extraction.tokens import Token, group_lines
from documind.normalize.dates import parse_date
from documind.ocr.readability import Action, ReadabilityReport

MDY = ExtractionSettings(date_order="MDY", today=dt.date(2026, 12, 31))


def page(*lines, height: float = 22.0) -> list[Token]:
    """Each line is [(x, "words"), ...], one below the other."""
    tokens, y = [], 40.0
    for line in lines:
        for x, text in line:
            for word in text.split():
                width = 0.55 * height * len(word)
                tokens.append(
                    Token(
                        f"t{len(tokens)}", word, BBox(x, y, x + width, y + height), 1.0, "unanimous"
                    )
                )
                x += width + 10
        y += height + 18
    return tokens


def run(tokens, settings=MDY, readability=None):
    return extract_fields(tokens, 600, 1400, settings, readability)


def receipt(*middle):
    """A narrow receipt (about 35 characters wide) with no routing wording."""
    return page(
        [(20, "CORNER CAFE")],
        [(20, "12 Main Street")],
        *middle,
        [(20, "Coffee"), (380, "3.50")],
        [(20, "Muffin"), (380, "6.50")],
        [(20, "Subtotal"), (380, "10.00")],
        [(20, "Tax"), (380, "0.80")],
        [(20, "Total"), (380, "10.80")],
    )


# --- dates (ADR-0054) ----------------------------------------------------------------------------


def test_a_label_glued_to_the_date_is_read_past() -> None:
    assert parse_date(":9/24/2016", "MDY").value == dt.date(2016, 9, 24)
    assert parse_date("DATE:-27-02-2014").value == dt.date(2014, 2, 27)
    assert parse_date("Time:2016/06/20").value == dt.date(2016, 6, 20)
    assert parse_date("10:57") is None  # a time is not a date


def test_the_one_date_on_a_receipt_is_its_date() -> None:
    x = run(receipt([(20, "9/24/2016 10:57 AM")]))
    f = x.fields["date"]
    assert f.value == dt.date(2016, 9, 24) and f.status == Status.EXTRACTED
    assert f.resolution == "single_date_on_page" and "date_unlabelled" in f.notes


def test_two_different_dates_leave_the_date_missing() -> None:
    x = run(receipt([(20, "9/24/2016 10:57 AM")], [(20, "Returns by 10/24/2016")]))
    assert x.fields["date"].value is None


def test_a_date_whose_order_is_unknown_is_not_guessed() -> None:
    x = run(receipt([(20, "03/04/2026 10:57")]), ExtractionSettings(today=dt.date(2026, 12, 31)))
    assert x.fields["date"].value is None


# --- routing (ADR-0055) --------------------------------------------------------------------------


def test_a_narrow_page_without_invoice_wording_is_a_receipt() -> None:
    lines = group_lines(receipt())
    assert text_width_chars(lines) <= NARROW_TEXT_CHARS
    kind = classify(lines, 1400)
    assert kind.kind == "receipt" and "narrow_text" in kind.signals


def test_a_wide_page_is_not_routed_by_width() -> None:
    wide = page(
        [(20, "Northwind Paper Co"), (700, "Accounts")],
        [(20, "Desk lamp with a long description"), (1400, "45.00")],
        [(20, "Total"), (1400, "45.00")],
        height=10.0,
    )
    lines = group_lines(wide)
    assert text_width_chars(lines) > NARROW_TEXT_CHARS
    assert classify(lines, 1400).kind == "unknown"


def test_invoice_wording_keeps_a_narrow_page_from_becoming_a_receipt() -> None:
    lines = group_lines(receipt([(20, "Invoice No: 4411")]))
    assert classify(lines, 1400).kind != "receipt"


# --- cut-off (ADR-0056) --------------------------------------------------------------------------


def cut(fallback: Action | None) -> ReadabilityReport:
    return ReadabilityReport(Action.RETAKE_PHOTO, ("document_cut_off",), 22.0, 10, 0, (), fallback)


def test_a_cut_photo_whose_total_the_arithmetic_confirms_goes_to_review() -> None:
    x = run(receipt([(20, "9/24/2016")]), readability=cut(Action.HUMAN_REVIEW))
    assert "R-ARITH-002" in x.fields["total"].confirmed_by
    assert x.decision.action == "human_review"
    assert "document_cut_off" in x.decision.reasons


def test_a_cut_photo_with_another_retake_reason_stays_a_retake() -> None:
    x = run(receipt([(20, "9/24/2016")]), readability=cut(None))
    assert x.decision.action == "retake_photo"


def test_a_cut_photo_without_a_confirmed_total_stays_a_retake() -> None:
    tokens = [t for t in receipt([(20, "9/24/2016")]) if t.text not in ("Tax", "0.80")]
    x = run(tokens, readability=cut(Action.HUMAN_REVIEW))
    assert not x.fields["total"].confirmed_by
    assert x.decision.action == "retake_photo"


def test_a_cut_photo_is_never_accepted() -> None:
    x = run(receipt([(20, "9/24/2016")]), readability=cut(Action.HUMAN_REVIEW))
    assert x.decision.action != "accept"


# --- supplier on receipts (ADR-0057) -------------------------------------------------------------


def test_a_receipts_name_is_the_first_line_above_its_contact_lines() -> None:
    x = run(
        page(
            [(20, "SALES RECEIPT")],
            [(20, "Corner Cafe")],
            [(20, "Dallas, TX 75225")],
            [(20, "Phone: 214-692-1299")],
            [(20, "Coffee"), (380, "3.50")],
            [(20, "Total"), (380, "3.50")],
        )
    )
    assert x.document_type.kind == "receipt"
    f = x.fields["supplier_name"]
    assert f.value == "Corner Cafe" and f.resolution == "receipt_header"


def test_no_name_above_the_contact_lines_leaves_the_supplier_missing() -> None:
    x = run(receipt())  # the name comes before the street address
    assert x.fields["supplier_name"].value == "CORNER CAFE"
    x = run(
        page(
            [(20, "12 Main Street")],
            [(20, "Coffee"), (380, "3.50")],
            [(20, "Total"), (380, "3.50")],
        )
    )
    assert x.fields["supplier_name"].value is None


# --- unreadable numbers (ADR-0058) ---------------------------------------------------------------


def word(text: str, agreement: float, seen: float | None = None):
    from documind.ocr.consensus import ConsensusWord

    return ConsensusWord(
        text=text, box=BBox(0, 0, 10, 10), method="majority", support=2, n_views=4,
        agreement=agreement, engine_confidence=0.9, granularity="word", readings=(),
        seen_agreement=agreement if seen is None else seen,
    )  # fmt: skip


def test_many_uncertain_numbers_is_a_soft_retake() -> None:
    from documind.ocr.readability import assess_readability

    words = [word("10.00", 0.5), word("0.80", 0.5), word("10.80", 1.0)]
    report = assess_readability(22.0, words)
    assert report.action == Action.RETAKE_PHOTO and report.reasons == ("numbers_unreadable",)
    assert report.fallback_action == Action.HUMAN_REVIEW
    tiny = assess_readability(5.0, words)  # too few pixels per character: the image itself
    assert tiny.reasons == ("insufficient_resolution",) and tiny.fallback_action is None


def test_unreadable_numbers_with_a_confirmed_total_go_to_review() -> None:
    soft = ReadabilityReport(
        Action.RETAKE_PHOTO, ("numbers_unreadable",), 22.0, 10, 8, (), Action.HUMAN_REVIEW
    )
    x = run(receipt([(20, "9/24/2016")]), readability=soft)
    assert x.decision.action == "human_review" and "numbers_unreadable" in x.decision.reasons
    tokens = [t for t in receipt([(20, "9/24/2016")]) if t.text not in ("Tax", "0.80")]
    assert run(tokens, readability=soft).decision.action == "retake_photo"
