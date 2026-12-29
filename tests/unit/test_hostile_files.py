"""Hostile and broken files fail fast with the right code (Stage 2.5, docs/SANDBOX_DESIGN.md).
The expensive files (rendering, OCR) are in E27 and the sandbox tests."""

import pytest

from documind.ingestion.images import sniff_format
from documind.pdf.text_layer import MAX_RENDER_PIXELS, PageTooLarge, render_dpi
from documind.sandbox import InProcess, ParseRejected
from documind.synth.hostile_files import HOSTILE_FILES

EXPENSIVE = {
    "page_6000pt",
    "blank_page_3000pt_scan",
    "pdf_image_bomb_30000px",
    "one_million_operations",
}
CHEAP = [h for h in HOSTILE_FILES if h.name not in EXPENSIVE]


def outcome(data: bytes) -> str:
    parser = InProcess()
    try:
        if data.startswith(b"%PDF"):
            parser.pdf(data, 200)
        elif sniff_format(data) is None:
            return "unsupported_format"
        else:
            parser.image(data)
    except ParseRejected as e:
        return e.code
    return "ok"


@pytest.mark.parametrize("hostile", CHEAP, ids=[h.name for h in CHEAP])
def test_a_hostile_file_has_an_allowed_outcome(hostile) -> None:
    assert outcome(hostile.make()) in hostile.allowed


def test_a_normal_page_is_rendered_at_the_asked_dpi() -> None:
    assert render_dpi(595, 842, 300) == 300  # A4 at 300 DPI: 8.7 MP


def test_an_oversized_page_is_rendered_smaller_to_fit() -> None:
    dpi = render_dpi(6000, 6000, 200)
    assert dpi < 200 and (6000 / 72 * dpi) ** 2 <= MAX_RENDER_PIXELS * 1.0001


@pytest.mark.parametrize(("width", "height"), [(14400, 14400), (1, 50000)], ids=["huge", "sliver"])
def test_a_page_too_large_even_at_72_dpi_is_refused(width, height) -> None:
    with pytest.raises(PageTooLarge):
        render_dpi(width, height, 200)
