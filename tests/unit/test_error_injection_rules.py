"""The two rules Stage 3.2 added after E14 (docs/ERROR_INJECTION_DESIGN.md): a printed label whose
value cannot be read is a review reason, and a partial payment is reviewed, not passed."""

import datetime as dt

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token

DMY = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def page(*lines: list[tuple[float, str]]) -> list[Token]:
    tokens = []
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                tokens.append(
                    Token(f"{word}@{x},{y}", word, BBox(x, y, x + width, y + 22), 1.0, "text_layer")
                )
                x += width + 10
    return tokens


def receipt(subtotal: str, paid: str = "2.00") -> list[Token]:
    return page(
        [(20, "Receipt: 101"), (400, "Date: 14/10/2026")],
        [(20, "Bananas"), (600, "2.00")],
        [(20, "SUBTOTAL"), (600, subtotal)],
        [(20, "TOTAL"), (600, "2.00")],
        [(20, "Paid by card"), (600, paid)],
    )


def test_a_clean_receipt_is_accepted() -> None:
    assert extract_fields(receipt("2.00"), 1000, 1400, DMY).decision.action == "accept"


def test_a_printed_label_with_an_unreadable_value_is_reviewed() -> None:
    # E14: "15,891.98" read as "15,89198" made the subtotal missing, and the invoice was accepted.
    x = extract_fields(receipt("2,0O"), 1000, 1400, DMY)
    assert x.fields["subtotal"].value is None
    assert x.fields["subtotal"].review_reasons == ("value_unreadable",)
    assert x.decision.action == "human_review"


def test_a_partial_payment_is_reviewed() -> None:
    # E14: a misread digit in "amount paid" looks exactly like a partial payment.
    x = extract_fields(receipt("2.00", paid="1.00"), 1000, 1400, DMY)
    [rule] = [r for r in x.validation if r.rule == "R-PAY-001"]
    assert rule.outcome == "fail" and rule.severity == "warning"
    assert x.decision.action == "human_review"


def test_a_field_below_the_confidence_threshold_is_reviewed() -> None:
    # Stage 4.2: the calibrated confidence becomes a review reason below the chosen threshold.
    from dataclasses import replace

    tokens = receipt("2.00")
    assert extract_fields(tokens, 1000, 1400, DMY).decision.action == "accept"
    strict = replace(DMY, min_field_confidence=1.01)  # no confidence reaches it
    x = extract_fields(tokens, 1000, 1400, strict)
    assert "low_field_confidence" in x.fields["total"].review_reasons
    assert x.decision.action == "human_review"
