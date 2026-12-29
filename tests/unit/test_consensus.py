"""Each test builds view readings by hand, so the expected consensus can be worked out on paper."""

import pytest

from documind.domain.geometry import BBox
from documind.ocr.base import OcrWord
from documind.ocr.consensus import (
    ConsensusConfig,
    ViewReading,
    build_consensus,
    character_vote,
    is_plausible_number,
)


def word(text: str, x0: float, x1: float, y0: float = 0, y1: float = 10, conf: float = 0.9):
    return OcrWord(text, conf, BBox(x0, y0, x1, y1), line_id=0)


def view(name: str, *words: OcrWord, weight: float = 1.0) -> ViewReading:
    return ViewReading(name, tuple(words), weight)


def test_no_words_gives_no_consensus() -> None:
    assert build_consensus([view("a"), view("b")]).words == []


def test_unanimous_views_average_their_boxes() -> None:
    result = build_consensus(
        [
            view("a", word("Total", 0, 40)),
            view("b", word("Total", 2, 42)),
            view("c", word("Total", 1, 41)),
        ]
    )
    [w] = result.words
    assert (w.text, w.method, w.support, w.n_views, w.agreement) == (
        "Total",
        "unanimous",
        3,
        3,
        1.0,
    )
    assert w.box == BBox(1, 0, 41, 10)
    assert w.granularity == "word"


def test_majority_beats_a_misread_digit_and_keeps_the_alternative() -> None:
    result = build_consensus(
        [
            view("a", word("180.00", 0, 50)),
            view("b", word("130.00", 0, 50)),
            view("c", word("180.00", 0, 50)),
        ]
    )
    [w] = result.words
    assert (w.text, w.method, w.support) == ("180.00", "majority", 2)
    assert [r.text for r in w.readings] == ["180.00", "130.00"]
    # Two exact agreements plus one reading that is 1 edit in 6 characters away.
    assert w.agreement == pytest.approx((1 + 1 + 5 / 6) / 3, abs=1e-4)


def test_a_word_only_one_view_found_is_kept_when_confident_and_dropped_when_not() -> None:
    confident = build_consensus([view("base"), view("sparse", word("2", 0, 6, conf=0.93))])
    [w] = confident.words
    assert (w.text, w.method, w.support, w.agreement) == ("2", "single_view", 1, 0.5)

    speck = build_consensus([view("base"), view("binary", word(".", 0, 3, conf=0.31))])
    assert speck.words == []
    assert [r.text for r in speck.dropped] == ["."]


def test_split_and_merged_words_form_one_region() -> None:
    split = (word("Invoice", 0, 50), word("No:", 55, 75))
    result = build_consensus(
        [view("a", *split), view("b", word("InvoiceNo:", 0, 75)), view("c", *split)]
    )
    assert [w.text for w in result.words] == ["Invoice", "No:"]
    assert all(w.method == "majority" and w.support == 2 for w in result.words)
    assert result.words[1].box == BBox(55, 0, 75, 10)


THREE_DIFFERENT_READINGS = [
    view("a", word("1,476.0O", 0, 60)),
    view("b", word("l,476.00", 0, 60)),
    view("c", word("1.476.00", 0, 60)),
]


def test_experimental_character_vote_rebuilds_a_value_no_single_view_read() -> None:
    result = build_consensus(THREE_DIFFERENT_READINGS, ConsensusConfig(character_vote=True))
    [w] = result.words
    assert (w.text, w.method, w.support) == ("1,476.00", "character_vote", 0)
    assert w.granularity == "estimated"  # no view produced this exact text, so no word box exists


def test_by_default_three_different_readings_fall_back_to_the_best_scored_one() -> None:
    """The character vote is off by default (0/55 correct in E15). The fallback picks an
    existing reading and is marked best_confidence, which readability treats as uncertain."""
    [w] = build_consensus(THREE_DIFFERENT_READINGS).words
    assert w.method == "best_confidence" and w.support == 1
    assert w.text in {"1,476.0O", "l,476.00", "1.476.00"}


def test_character_vote_handles_a_dropped_character() -> None:
    voted = character_vote([("INV-2026-0042", 1.0), ("INV-2O26-0042", 1.0), ("INV-2026-042", 1.0)])
    assert voted == "INV-2026-0042"


def test_plausibility_bonus_prefers_a_well_formed_amount_in_a_one_to_one_tie() -> None:
    views = [
        view("a", word("1,476.00", 0, 60, conf=0.80)),
        view("b", word("1,47600", 0, 60, conf=0.85)),
    ]
    assert build_consensus(views).words[0].text == "1,476.00"
    no_bonus = build_consensus(views, ConsensusConfig(plausibility_bonus=0.0))
    assert no_bonus.words[0].text == "1,47600"  # without the prior, raw confidence wins
    assert no_bonus.words[0].method == "best_confidence"


@pytest.mark.parametrize("text", ["1,476.00", "476", "1.476,00", "03/04/2026", "23%", "1476.00"])
def test_plausible_numbers(text: str) -> None:
    assert is_plausible_number(text)


@pytest.mark.parametrize("text", ["1,47600", "1,476.0O", "14,76.00", "INV-2026"])
def test_implausible_numbers(text: str) -> None:
    assert not is_plausible_number(text)


def test_different_lines_and_neighbouring_words_stay_separate() -> None:
    line1 = (word("Total", 0, 40), word("EUR", 45, 70))
    line2 = (word("Total", 0, 40, y0=30, y1=40),)
    result = build_consensus([view("a", *line1, *line2), view("b", *line1, *line2)])
    assert [w.text for w in result.words] == ["Total", "EUR", "Total"]
    assert result.words[2].box.y0 == 30


def test_view_weights_change_the_vote() -> None:
    views = [
        view("a", word("8", 0, 6)),
        view("b", word("3", 0, 6)),
        view("c", word("8", 0, 6), weight=0.2),
        view("d", word("3", 0, 6), weight=3.0),
    ]
    # 2 views each: a tie in support, so the weighted score decides.
    assert build_consensus(views).words[0].text == "3"
