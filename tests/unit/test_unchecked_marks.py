"""ADR-0081: a document with pen marks cannot be approved until a person answered each mark."""

import json
from pathlib import Path

from documind import review as rv
from documind.verification.edits import edit_row
from documind.verification.items import effective_items

FIXTURE = Path(__file__).parents[1] / "fixtures" / "verification" / "photo-7343.result.json"
REVIEWED = {"value": "1.00", "state": "confirmed", "by": "a", "at": "t", "note": None}


def result(marks: dict, notes: tuple[str, ...] = ()) -> dict:
    out = json.loads(FIXTURE.read_text(encoding="utf-8"))
    out["source"]["text_layer_check"] = {"pen_marks": marks, "drawing_notes": list(notes)}
    return out


def unchecked(r: dict, reviewed: dict | None = None, items: dict | None = None) -> list[str]:
    return rv.unchecked_marks(r, reviewed, effective_items(r, items))


def test_nothing_is_open_without_marks() -> None:
    plain = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert unchecked(plain) == []  # a photo: no text-layer check at all
    assert unchecked(result({})) == []


def test_a_marked_value_is_open_until_that_value_is_reviewed() -> None:
    r = result({"total": "crossed", "date": "beside"})
    assert unchecked(r) == ["pen_mark_unchecked:date", "pen_mark_unchecked:total"]
    assert unchecked(r, {"supplier_name": REVIEWED, "total": REVIEWED}) == [
        "pen_mark_unchecked:date"
    ]
    assert unchecked(r, {"date": REVIEWED, "total": REVIEWED}) == []


def edit(r: dict, changes: dict, confirm: list[str], removed: bool | None = None) -> dict:
    return edit_row(r, {}, "m4", changes, confirm, removed, "a", "t", "why")[0]


def test_a_marked_cell_is_open_until_that_cell_is_reviewed_or_its_row_removed() -> None:
    r = result({"item:4:amount": "crossed"})
    code = ["pen_mark_unchecked:item:m4:amount"]
    assert unchecked(r) == code
    assert unchecked(r, items=edit(r, {"description": "Gloves"}, [])) == code
    assert unchecked(r, items=edit(r, {"amount": "5.70"}, [])) == []
    assert unchecked(r, items=edit(r, {}, ["amount"])) == []
    assert unchecked(r, items=edit(r, {}, [], removed=True)) == []


def test_a_mark_on_an_unknown_row_is_never_hidden() -> None:
    assert unchecked(result({"item:999:amount": "crossed"})) == [
        "pen_mark_unchecked:item:999:amount"
    ]


def test_only_drawing_notes_can_be_ticked_off() -> None:
    marks = unchecked(result({"total": "crossed"}, ("ink",)))
    assert marks == ["pen_mark_unchecked:total", rv.NOTES_UNCHECKED]
    assert rv.approval_blockers({}, [], [], (), [], marks) == marks
    assert rv.approval_blockers({}, [], marks, (), [], marks) == ["pen_mark_unchecked:total"]
