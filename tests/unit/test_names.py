"""Fix 3b: an OCR word that is not a word becomes the word it most likely was, from a learned
vocabulary and confusion model (src/documind/lexicon, scripts/build_names.py)."""

import datetime as dt

import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.names import NOTE, best_word, model
from documind.extraction.tokens import Token


def test_the_learned_files_ship_with_the_package() -> None:
    m = model()
    assert m is not None and m.margin >= 0  # the Bayes rule, or stricter if dev showed harms
    assert {"ml", "gr"} <= m.units  # learned from CORD train, not typed in


def test_a_confident_misread_is_corrected() -> None:
    # "500m!": a number with a unit learned from CORD train, one likely change away
    assert best_word("500m!") == "500ml"


@pytest.mark.parametrize(
    ("read", "readings", "meant"),
    [("SHARGE", ("SHARGE", "CHARGE"), "CHARGE"), ("Prasters", ("Prasters", "Plasters"), "Plasters"),
     ("jiant", ("jiant", "giant"), "giant")],
)  # fmt: skip
def test_a_word_one_engine_read_is_chosen_when_the_evidence_is_strong(read, readings, meant):
    assert best_word(read, readings) == meant


@pytest.mark.parametrize("word", ["gioves", "Prasters", "Kolonel", "TUTUP", "Bandeng", "SHARGE"])
def test_below_the_fitted_margin_a_word_stays_as_read(word) -> None:
    # The margin was fitted on bench-real dev so that no right word there is changed: right
    # Indonesian words ("Kolonel", "TUTUP", "Bandeng") stay, and so do weaker fixes.
    assert best_word(word) is None


@pytest.mark.parametrize("word", ["Greek", "incl.", "1L", "6x", "250g", "Toothpaste", "Lid"])
def test_a_known_word_or_a_number_with_a_unit_stays(word) -> None:
    assert best_word(word) is None


@pytest.mark.parametrize("word", ["lkg", "Una", "oi", "Nerthwind"])
def test_an_unclear_or_short_word_stays_for_the_reviewer(word) -> None:
    # several words fit about as well, the word is too short, or nothing is one change away
    assert best_word(word) is None


def _receipt(lines: list[str], method: str) -> list[Token]:
    tokens = []
    for y, text in enumerate(lines):
        x = 10.0
        for word in text.split():
            box = BBox(x, 20.0 + 30 * y, x + 12 * len(word), 34.0 + 30 * y)
            tokens.append(Token(f"t{len(tokens)}", word, box, 1.0, method))
            x += 12 * len(word) + 10
    return tokens


LINES = [
    "Receipt 0042",
    "Date 12/03/2026",
    "Olive oil 500m! 6.20",
    "Garden gioves 4.10",
    "Total 10.30",
]  # fmt: skip  ("gioves" is below the margin: it stays)
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def test_item_names_read_by_ocr_are_corrected_and_noted() -> None:
    x = extract_fields(_receipt(LINES, "unanimous"), 600, 300, SETTINGS)
    assert [i.description for i in x.line_items] == ["Olive oil 500ml", "Garden gioves"]
    assert NOTE in x.line_items[0].notes and NOTE not in x.line_items[1].notes
    # the evidence keeps what the OCR read
    assert "500m!" in [e.text for e in x.line_items[0].evidence]


def test_a_text_layer_is_exact_and_never_corrected() -> None:
    x = extract_fields(_receipt(LINES, "text_layer"), 600, 300, SETTINGS)
    assert [i.description for i in x.line_items] == ["Olive oil 500m!", "Garden gioves"]
