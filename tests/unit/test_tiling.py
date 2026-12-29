"""Long receipts read in overlapping bands: duplicates, repeated rows, cut lines, order."""

from documind.domain.geometry import BBox
from documind.ocr.base import OcrWord
from documind.ocr.tiling import Band, merge_bands, plan_bands


def w(text: str, x0: float, y0: float, x1: float, y1: float) -> OcrWord:
    return OcrWord(text, 0.9, BBox(x0, y0, x1, y1), line_id=0)


def test_a_small_page_is_one_band() -> None:
    assert plan_bands(1000, 500, 2.0, 12_000_000, 12.0) == [Band(0, 1000)]


def test_bands_cover_the_page_with_overlap_and_respect_the_pixel_budget() -> None:
    bands = plan_bands(6000, 800, 3.0, 12_000_000, 12.0)
    assert bands[0].y0 == 0 and bands[-1].y1 == 6000
    for a, b in zip(bands, bands[1:], strict=False):
        assert b.y0 < a.y1  # consecutive bands overlap
        assert a.y1 - b.y0 >= 3 * 12  # by at least 3 text heights
    for band in bands[:-1]:
        assert (band.y1 - band.y0) * 800 * 3.0**2 <= 12_000_000


def test_a_line_read_by_two_bands_is_kept_once() -> None:
    page_height = 1000
    first, second = Band(0, 520), Band(440, 1000)
    in_overlap = w("TOTAL", 10, 470, 80, 490)
    merged = merge_bands([(first, [in_overlap]), (second, [in_overlap])], page_height, 12.0)
    assert [x.text for x in merged] == ["TOTAL"]


def test_identical_products_on_different_rows_are_both_kept() -> None:
    rows = [
        w("Milk", 10, 100, 50, 115),
        w("1.23", 200, 100, 240, 115),
        w("Milk", 10, 130, 50, 145),
        w("1.23", 200, 130, 240, 145),
    ]
    merged = merge_bands([(Band(0, 1000), rows)], 1000, 12.0)
    assert [x.text for x in merged] == ["Milk", "1.23", "Milk", "1.23"]


def test_a_line_cut_by_a_band_edge_is_taken_from_the_band_that_saw_it_whole() -> None:
    first, second = Band(0, 520), Band(440, 1000)
    cut = w("1Z.4", 200, 505, 240, 520)  # the bottom of the band cuts through the line
    whole = w("12.49", 200, 505, 240, 525)
    merged = merge_bands([(first, [cut]), (second, [whole])], 1000, 12.0)
    assert [x.text for x in merged] == ["12.49"]


def test_reading_order_comes_from_the_page_not_from_the_band_order() -> None:
    first, second = Band(0, 520), Band(440, 1000)
    item = w("Bananas", 10, 100, 80, 115)
    total = w("TOTAL", 10, 900, 80, 915)
    merged = merge_bands([(second, [total]), (first, [item])], 1000, 12.0)
    assert [x.text for x in merged] == ["Bananas", "TOTAL"]
