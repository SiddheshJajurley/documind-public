import datetime as dt

import pytest

from documind.normalize.dates import parse_date


@pytest.mark.parametrize(
    ("text", "expected", "order"),
    [
        ("27/12/2026", dt.date(2026, 12, 27), "DMY"),  # no month 27: the text decides
        ("12/27/2026", dt.date(2026, 12, 27), "MDY"),
        ("2026-10-21", dt.date(2026, 10, 21), "YMD"),
        ("21 Oct 2026", dt.date(2026, 10, 21), "named"),
        ("21-Oct-2026", dt.date(2026, 10, 21), "named"),
        ("Oct 21, 2026", dt.date(2026, 10, 21), "named"),
        ("21 October 2026", dt.date(2026, 10, 21), "named"),
        ("05/05/2026", dt.date(2026, 5, 5), "same"),  # both orders give the same date
        ("27.12.26", dt.date(2026, 12, 27), "DMY"),  # two-digit year
    ],
)
def test_unambiguous_dates(text: str, expected: dt.date, order: str) -> None:
    parsed = parse_date(text)
    assert parsed is not None and (parsed.value, parsed.order) == (expected, order)


def test_03_04_is_ambiguous_until_something_decides() -> None:
    parsed = parse_date("03/04/2026")
    assert parsed.ambiguous and parsed.value is None
    assert set(parsed.readings) == {dt.date(2026, 4, 3), dt.date(2026, 3, 4)}
    assert parse_date("03/04/2026", order_hint="DMY").value == dt.date(2026, 4, 3)
    assert parse_date("03/04/2026", order_hint="MDY").value == dt.date(2026, 3, 4)
    assert parse_date("03/04/2026", order_hint="DMY").decided_by == "hint"


@pytest.mark.parametrize(
    "text",
    ["31/02/2026", "2026-13-01", "Date:", "19:41", "INV-2026-0042", "1,476.00", "32 Oct 2026"],
)
def test_not_dates(text: str) -> None:
    assert parse_date(text) is None
