"""Where one document ends and the next begins (Stage 6.1, pipeline.pages.segment): each rule of
the table, including the uncertain cases E30's generated files never produce."""

from dataclasses import dataclass

from documind.pipeline.pages import Group, segment


@dataclass
class Page:
    number: str | None = None
    titled: bool = False
    has_total: bool = False
    marker: tuple[int, int] | None = None


def groups(*pages: Page) -> list[tuple[tuple[int, ...], bool]]:
    return [(g.pages, g.uncertain) for g in segment(list(pages))]


def test_a_page_marker_decides() -> None:
    assert groups(Page("A", True, marker=(1, 2)), Page(marker=(2, 2))) == [((0, 1), False)]
    assert groups(Page("A", True, True, marker=(1, 1)), Page("A", True, marker=(1, 1))) == [
        ((0,), False),
        ((1,), False),
    ]


def test_a_different_document_number_starts_a_new_document() -> None:
    assert groups(Page("A", True, True), Page("B", True, True)) == [((0,), False), ((1,), False)]
    assert groups(Page("A"), Page("B")) == [((0,), False), ((1,), False)]  # receipts: no titles


def test_a_repeated_header_with_the_same_number_continues() -> None:
    assert groups(Page("A", True), Page("A", True, True)) == [((0, 1), False)]


def test_a_page_with_nothing_new_continues() -> None:
    assert groups(Page("A", True), Page(), Page(has_total=True)) == [((0, 1, 2), False)]


def test_a_title_without_a_number_is_uncertain_either_way() -> None:
    # After a complete document (it has its total): probably a new one, but uncertain.
    assert groups(Page("A", True, True), Page(None, True)) == [((0,), False), ((1,), True)]
    # Before the total: probably the same one, also uncertain.
    assert groups(Page("A", True), Page(None, True)) == [((0, 1), True)]


def test_no_pages_no_documents() -> None:
    assert segment([]) == [] and Group((0,)).uncertain is False
