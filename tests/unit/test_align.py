import pytest

from documind.text.align import align, levenshtein, normalized_edit_distance


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ("kitten", "sitting", 3),  # the textbook example: 2 substitutions + 1 insertion
        ("1,476.00", "1,476.0O", 1),
        ("", "abc", 3),
        ("same", "same", 0),
    ],
)
def test_levenshtein(a: str, b: str, distance: int) -> None:
    assert levenshtein(a, b) == distance
    assert levenshtein(b, a) == distance


def test_normalized_distance_is_between_zero_and_one() -> None:
    assert normalized_edit_distance("", "") == 0.0
    assert normalized_edit_distance("abc", "xyz") == 1.0
    assert normalized_edit_distance("1,476.00", "1,476.0O") == pytest.approx(1 / 8)


@pytest.mark.parametrize(("a", "b"), [("kitten", "sitting"), ("1476.00", "1,476.0"), ("", "x")])
def test_alignment_reproduces_both_strings_at_minimum_cost(a: str, b: str) -> None:
    ops = align(a, b)
    assert "".join(x for x, _ in ops if x is not None) == a
    assert "".join(y for _, y in ops if y is not None) == b
    assert sum(x != y for x, y in ops) == levenshtein(a, b)
