import pytest

from documind.domain.geometry import BBox
from documind.evaluation.ocr_metrics import LabeledBox, WordScore, score_words, values_read_exactly

TRUTH = [LabeledBox("Total", BBox(0, 0, 40, 10)), LabeledBox("1,476.00", BBox(50, 0, 110, 10))]


def test_perfect_reading() -> None:
    s = score_words(TRUTH, TRUTH)
    assert (s.word_accuracy, s.numeric_accuracy, s.cer, s.false_positives) == (1.0, 1.0, 0.0, 0)


def test_one_wrong_character_in_the_amount() -> None:
    s = score_words(TRUTH, [TRUTH[0], LabeledBox("1,476.0O", BBox(50, 0, 110, 10))])
    assert (s.correct, s.numeric_correct, s.char_errors) == (1, 0, 1)
    assert s.cer == pytest.approx(1 / 13)  # 13 truth characters: 5 + 8


def test_a_split_amount_counts_as_wrong_and_a_missing_word_costs_its_length() -> None:
    split = [LabeledBox("1,476", BBox(50, 0, 85, 10)), LabeledBox(".00", BBox(86, 0, 110, 10))]
    s = score_words(TRUTH, split)
    assert s.correct == 0  # "Total" missing, "1,476 .00" != "1,476.00"
    assert s.char_errors == 5 + 1  # all of "Total", plus the inserted space


def test_text_far_from_any_truth_word_is_a_false_positive() -> None:
    s = score_words(TRUTH, [*TRUTH, LabeledBox("|", BBox(500, 500, 503, 520))])
    assert s.false_positives == 1 and s.word_accuracy == 1.0


def test_scores_add_up_across_pages() -> None:
    total = WordScore(10, 8, 4, 3, 5, 50, 1) + WordScore(10, 10, 4, 4, 0, 50, 0)
    assert (total.word_accuracy, total.numeric_accuracy, total.cer) == (0.9, 7 / 8, 0.05)


def test_key_values_must_be_read_as_one_exact_word() -> None:
    assert values_read_exactly(["1,476.00", "INV-1"], TRUTH) == {"1,476.00": True, "INV-1": False}
