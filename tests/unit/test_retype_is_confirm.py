"""Remediation R-06 (audit F-07): typing the machine's own number is confirming it."""

import json
from pathlib import Path

import pytest

from documind.review import same_number
from documind.verification import edits as ve

FIXTURE = Path(__file__).parents[1] / "fixtures" / "verification" / "photo-7343.result.json"


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("370", "370.00", True),
        ("370.0", "370", True),
        ("-5.70", "-5.7", True),
        ("370", "3.70", False),
        ("370", None, False),
        (None, None, False),  # nothing typed is never "the same number"
        ("abc", "abc", False),  # text is not a number
    ],
)
def test_same_number(a, b, same) -> None:
    assert same_number(a, b) is same


@pytest.mark.parametrize("typed", ["370", "370.00"])
def test_retyping_a_rows_machine_amount_is_recorded_as_confirming_it(typed) -> None:
    result = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state, events = ve.edit_row(result, {}, "m4", {"amount": typed}, [], None, "R", "t", None)
    [event] = events
    assert (event.action, event.new_value, event.machine_value) == ("confirm_item", "370", "370")
    assert state["rows"]["m4"]["reviewed"]["amount"]["state"] == "confirmed"


def test_a_different_amount_is_still_a_correction() -> None:
    result = json.loads(FIXTURE.read_text(encoding="utf-8"))
    _, [event] = ve.edit_row(result, {}, "m4", {"amount": "3.70"}, [], None, "R", "t", None)
    assert event.action == "correct_item" and event.new_value == "3.70"
