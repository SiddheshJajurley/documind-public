"""The evidence linker (Stage 3.3): find the words that show a value, in any printed format;
never "locate" a value that is not there."""

import datetime as dt
from decimal import Decimal

from documind.domain.geometry import BBox
from documind.extraction.linker import ground
from documind.extraction.tokens import Token, group_lines


def page(*rows: list[str]) -> list:
    tokens, n = [], 0
    for r, words in enumerate(rows):
        x = 10.0
        for word in words:
            tokens.append(
                Token(f"t{n}", word, BBox(x, 20 * r, x + 8 * len(word), 20 * r + 12), 1.0, "test")
            )
            x += 8 * len(word) + 8
            n += 1
    return group_lines(tokens)


def texts(value, lines) -> list[tuple[str, str]]:
    return [(g.status, g.text) for g in ground(value, lines)]


def test_an_amount_is_found_in_any_print_style() -> None:
    for printed in (["1,234.56"], ["1.234,56"], ["EUR", "1,234.56"], ["1234.56"]):
        assert texts(Decimal("1234.56"), page(["Total", *printed])) != []


def test_an_amount_printed_twice_has_two_locations() -> None:
    lines = page(["TOTAL", "212.54"], ["Paid", "by", "card", "212.54"])
    assert texts(Decimal("212.54"), lines) == [("located", "212.54"), ("located", "212.54")]


def test_a_date_is_found_whatever_its_format() -> None:
    for printed in (["03/06/2026"], ["3", "Jun", "2026"], ["2026-06-03"]):
        assert texts(dt.date(2026, 6, 3), page(["Date:", *printed]))


def test_a_value_that_is_not_on_the_page_is_not_located() -> None:
    lines = page(["Total", "1,234.56"], ["Invoice", "No:", "INV-2026-2716"])
    assert texts(Decimal("1234.57"), lines) == []
    assert texts(dt.date(2026, 6, 4), lines) == []


def test_a_near_miss_text_is_partial_never_located() -> None:
    lines = page(["Invoice", "No:", "INV-2026-2716"])
    assert texts("INV-2026-2716", lines) == [("located", "INV-2026-2716")]
    assert texts("INV-2026-2717", lines) == [("partial", "INV-2026-2716")]


def test_a_name_over_several_words_is_located_as_one_span() -> None:
    lines = page(["Fabrikam", "Furniture", "Ltd"], ["Invoice"])
    assert texts("Fabrikam Furniture Ltd", lines) == [("located", "Fabrikam Furniture Ltd")]


def test_a_near_miss_inside_the_name_does_not_hide_the_exact_name() -> None:
    lines = page(["Northwind", "Paper", "Co", "Invoice", "No:", "INV-1"])
    assert texts("Northwind Paper Co", lines)[0] == ("located", "Northwind Paper Co")
