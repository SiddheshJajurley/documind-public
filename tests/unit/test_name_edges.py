"""Item names trimmed at their edges on evidence (docs/NAME_EDGES_DESIGN.md): column gaps, marks
only some OCR views saw, symbols real names never use at an edge, and a leading quantity."""

import datetime as dt
from decimal import Decimal

import pytest

from documind.domain.geometry import BBox
from documind.extraction import name_edges
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.name_edges import EdgeModel, leading_quantity, trim, unglued
from documind.extraction.tokens import Token

MODEL = EdgeModel(gap=2.4, agreement=0.3, start_symbols=frozenset("*+=-[("),
                  end_symbols=frozenset(")*=%.]-"))  # fmt: skip


@pytest.fixture(autouse=True)
def fixed_model(monkeypatch):
    monkeypatch.setattr(name_edges, "model", lambda: MODEL)


def _row(*words, method="unanimous", gaps=None) -> list[Token]:
    """Words of 10 px per character, one character apart unless `gaps` (in characters) says."""
    tokens, x = [], 0.0
    for k, word in enumerate(words):
        text, agreement = word if isinstance(word, tuple) else (word, 0.9)
        tokens.append(Token(f"t{k}", text, BBox(x, 0, x + 10 * len(text), 12), agreement, method))
        x += 10 * len(text) + 10 * (gaps[k] if gaps and k < len(gaps) else 1)
    return tokens


def _text(tokens) -> str:
    return " ".join(t.text for t in tokens)


def test_pieces_across_a_column_gap_are_left_out() -> None:
    kept, out = trim(_row("Toothpaste", "26", "20.69", gaps=[5, 1]))
    assert _text(kept) == "Toothpaste" and out == {"t1", "t2"}


def test_a_stray_word_only_some_views_saw_weighs_less() -> None:
    kept, _ = trim(_row(("SERIES", 0.2), "Eggs", "x12", gaps=[6, 1]))
    assert _text(kept) == "Eggs x12"


@pytest.mark.parametrize(
    ("words", "name"),
    [(("|", "Dish", "soap"), "Dish soap"),  # "|" never starts a real name
     (("Orange", "juice", "1L", ("-", 0.12)), "Orange juice 1L"),  # a mark one view saw
     (("*", "MINERAL", "WATER"), "* MINERAL WATER"),  # real names start with "*"
     (("PAKET", "DOSIRAK", "3"), "PAKET DOSIRAK 3")],  # a number inside the name's column
)  # fmt: skip
def test_marks_at_the_edges(words, name) -> None:
    assert _text(trim(_row(*words))[0]) == name


def test_a_glued_symbol_real_names_never_use_is_removed() -> None:
    assert unglued("�Pasta 500g") == "Pasta 500g"
    assert unglued("[RICHE] WHITE") == "[RICHE] WHITE"
    assert unglued("ROASTED MT ( R )") == "ROASTED MT ( R )"


def test_a_text_layer_is_never_trimmed() -> None:
    words = _row("|", "Dish", "soap", "26", gaps=[1, 1, 6], method="text_layer")
    assert trim(words) == (words, set())


@pytest.mark.parametrize(
    ("first", "quantity", "unit", "amount", "expected"),
    [("1", None, None, Decimal(50000), 1),  # "1 TRUFFLE CREAM 50.000"
     ("3", None, Decimal(2), Decimal(6), 3),  # 3 x 2 = 6 confirms it
     ("7", None, None, Decimal(9000), None),  # "7 UP CAN": nothing confirms 7
     ("1", Decimal(2), None, Decimal(6), None)],  # the row already has its quantity
)  # fmt: skip
def test_a_leading_quantity_needs_arithmetic(first, quantity, unit, amount, expected) -> None:
    assert leading_quantity(_row(first, "TRUFFLE"), quantity, unit, amount) == expected


def test_a_receipt_row_is_trimmed_and_noted() -> None:
    tokens = []
    for y, (text, gap) in enumerate([("Receipt 0042", 1), ("Date 12/03/2026", 1),
                                     ("| Dish soap 4.10", 1), ("Total 4.10", 1)]):  # fmt: skip
        x = 10.0
        for word in text.split():
            box = BBox(x, 20.0 + 30 * y, x + 12 * len(word), 34.0 + 30 * y)
            tokens.append(Token(f"t{len(tokens)}", word, box, 0.9, "unanimous"))
            x += 12 * len(word) + 12 * gap
    settings = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    [item] = extract_fields(tokens, 600, 300, settings).line_items
    assert item.description == "Dish soap" and name_edges.NOTE in item.notes
    assert [e.text for e in item.evidence if e.role == "other"] == ["|"]
