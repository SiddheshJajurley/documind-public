"""Readings OCR got right but extraction used to drop (found by attributing every lost value on
the E19 photos to "OCR lost it" or "extraction dropped it")."""

import datetime as dt
from decimal import Decimal

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.labels import _approximate
from documind.extraction.tokens import Token, group_lines

DMY = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def tok(text, x0, y0, x1, y1):
    return Token(f"{text}@{x0},{y0}", text, BBox(x0, y0, x1, y1), 1.0, "unanimous")


def test_noise_specks_do_not_join_or_end_a_row() -> None:
    # Photo C_folded 306: "Eggs x12 ee en 22.18 cme ee", the specks 2 px tall on 20 px text.
    rows = [tok("Eggs", 30, 100, 80, 120), tok("en", 250, 108, 270, 110),
            tok("22.18", 380, 100, 440, 120), tok("cme", 450, 108, 480, 110)]  # fmt: skip
    [line] = group_lines(
        rows + [tok(f"w{k}", 30, 200 + 40 * k, 80, 220 + 40 * k) for k in range(3)]
    )[:1]
    assert line.text == "Eggs 22.18"


def test_a_row_ending_in_junk_keeps_its_amount() -> None:
    # Photo C_faded_shadow 302: "Bananas 54.96 Ve" and "Oat biscuits 15.80 ." lost their amounts.
    tokens = [tok("Receipt:", 20, 20, 110, 42), tok("101", 120, 20, 156, 42),
              tok("Bananas", 20, 80, 104, 102), tok("54.96", 600, 80, 660, 102),
              tok("Ve", 690, 80, 714, 90),
              tok("Oat", 20, 120, 56, 142), tok("15.80", 600, 120, 660, 142),
              tok(".", 670, 136, 674, 142),
              tok("Milk", 20, 160, 68, 182), tok("1.00", 600, 160, 648, 182)]  # fmt: skip
    x = extract_fields(tokens, 1000, 1400, DMY)
    assert [i.amount for i in x.line_items] == [Decimal("54.96"), Decimal("15.80"), Decimal("1.00")]


def test_a_fanned_page_groups_rows_by_the_local_slope() -> None:
    # Rows sloping 0.06 at the top, easing to 0 at the bottom, as measured on photo
    # E_two_receipts 304 (-0.064 at the top, -0.007 at the bottom).
    tokens = []
    for row in range(12):
        y = 100 + row * 60
        slope = 0.06 * (1 - row / 11)
        for k, word in enumerate(("aa", "bb", "cc", "dd")):
            x0 = 40 + k * 60
            tokens.append(tok(f"{word}{row}", x0, y + slope * x0, x0 + 40, y + 20 + slope * x0))
        tokens.append(tok(f"{row}.00", 700, y + slope * 700, 760, y + 20 + slope * 700))
    lines = group_lines(tokens)
    assert len(lines) == 12
    assert all(ln.tokens[-1].text == f"{k}.00" for k, ln in enumerate(lines))


def test_a_label_read_with_two_letters_wrong_is_still_a_label() -> None:
    assert _approximate("recegt")[:2] == ("document_number", "receipt")
    assert _approximate("totai")[:2] == ("total", "total")
    for word in ("tomatoes", "bread", "cream", "dates"):
        assert _approximate(word) is None


def test_a_lost_decimal_point_is_restored_only_when_the_arithmetic_confirms_it() -> None:
    # Photo C_blurry 306: subtotal "46354" and tax "3827" for 463.54 and 38.27 (VAT 9% incl.).
    tokens = [tok("SUBTOTAL", 20, 100, 116, 122), tok("46354", 600, 100, 660, 122),
              tok("incl.", 20, 140, 80, 162), tok("VAT", 90, 140, 126, 162),
              tok("9%", 136, 140, 160, 162),
              tok("3827", 600, 140, 648, 162),
              tok("TOTAL", 20, 180, 80, 202), tok("463.54", 600, 180, 672, 202)]  # fmt: skip
    x = extract_fields(tokens, 1000, 1400, DMY)
    assert x.fields["subtotal"].value == Decimal("463.54")
    assert x.fields["tax"].value == Decimal("38.27")
    assert "decimal_point_restored" in x.fields["subtotal"].notes
    # Without a rule that confirms it, "46354" stays as read and is flagged.
    alone = extract_fields(tokens[:2], 1000, 1400, DMY)
    assert alone.fields["subtotal"].value == Decimal("46354")
