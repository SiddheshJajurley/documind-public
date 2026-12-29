"""ADR-0080: a value somebody drew on is never accepted from the text layer. The strokes are drawn
with PDFium as a tablet's pen writes them: paths on the page, unknown to the text layer."""

import datetime as dt
import io

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings
from documind.pdf import marks
from documind.pdf.text_layer import PDFIUM_LOCK, open_page
from documind.pipeline.process import process_all, process_bytes
from documind.synth.invoice import make_invoice

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
FOUR = [(0.7, 0), (0.65, 1), (0.05, 0.35), (0.95, 0.38)]  # one digit, in a unit square


def stroke(page, points, width=1.5) -> None:
    path = raw.FPDFPageObj_CreateNewPath(*points[0])
    for point in points[1:]:
        raw.FPDFPath_LineTo(path, *point)
    raw.FPDFPageObj_SetStrokeColor(path, 20, 30, 120, 255)
    raw.FPDFPageObj_SetStrokeWidth(path, width)
    raw.FPDFPath_SetDrawMode(path, 0, 1)
    raw.FPDFPage_InsertObject(page, path)


def draw(pdf: bytes, how, page_index: int = 0) -> bytes:
    """The PDF after `how(page, width, height)` drew on it."""
    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(pdf)
        page = document[page_index]
        how(page, *page.get_size())
        raw.FPDFPage_GenerateContent(page)
        out = io.BytesIO()
        document.save(out)
        page.close()
        document.close()
    return out.getvalue()


def value_box(pdf: bytes, field: str) -> BBox:
    """Where the value stands, in fractions of the page."""
    x = process_bytes(pdf, SETTINGS, None, verify_text_layer=False).extraction
    [box, *_] = [e.box for e in x.fields[field].evidence if e.role == "value"]
    return box.normalized(*x.page_size)


def cross_out(box: BBox):
    def how(page, w, h):
        y0, y1 = h - box.y0 * h, h - box.y1 * h
        middle = (y0 + y1) / 2
        stroke(page, [(box.x0 * w - 3, middle - 1.5), (box.x1 * w + 3, middle + 1.5)])

    return how


def write_below(box: BBox):
    def how(page, w, h):
        size, top = 14, h - box.y1 * h - 4
        for k in range(3):
            x = box.x0 * w + 10 * k
            stroke(page, [(x + 8 * a, top - size + size * b) for a, b in FOUR])

    return how


def reasons(pdf: bytes) -> tuple[str, ...]:
    # No OCR engine: only "text_layer_unverified" is there for every PDF.
    x = process_bytes(pdf, SETTINGS, None).extraction
    return tuple(r for r in x.decision.reasons if r != "text_layer_unverified")


@pytest.mark.parametrize("field", ["total", "date", "document_number"])
def test_a_crossed_out_value_goes_to_review(field) -> None:
    pdf = make_invoice(1000).pdf
    assert reasons(pdf) == ()
    assert f"{field}:pen_mark" in reasons(draw(pdf, cross_out(value_box(pdf, field))))


@pytest.mark.parametrize("field", ["total", "date"])
def test_a_value_scribbled_out_with_a_broad_pen_goes_to_review(field) -> None:
    """The more ink, the surer the sign: a dense scribble used to pass for a shaded cell."""
    pdf = make_invoice(1000).pdf
    box = value_box(pdf, field)

    def scribble(page, w, h):
        x0, x1, top, bottom = box.x0 * w - 2, box.x1 * w + 2, h - box.y0 * h, h - box.y1 * h
        middle, reach = (top + bottom) / 2, 0.3 * (top - bottom)
        turns = [(x1 if k % 2 else x0, middle + reach * (k / 3 - 1)) for k in range(7)]
        stroke(page, turns, 1.8)

    assert f"{field}:pen_mark" in reasons(draw(pdf, scribble))


def test_one_digit_written_over_with_a_felt_pen_goes_to_review() -> None:
    pdf = make_invoice(1000).pdf
    box = value_box(pdf, "date")

    def one(page, w, h):
        x, top, size = box.x0 * w, h - box.y0 * h, (box.y1 - box.y0) * h
        shape = [(0.4, 0), (0.1, -1)]
        stroke(page, [(x + size * (0.5 + a), top + size * b) for a, b in shape], 0.5 * size)

    assert "date:pen_mark" in reasons(draw(pdf, one))


def test_a_value_in_a_dark_cell_is_not_crossed_out() -> None:
    dark = np.zeros((100, 300), np.uint8)
    dark[20:80, 10:290] = 1  # white print on a dark band: the ink fills the word's box
    assert not marks.crossed(dark, BBox(100, 35, 200, 65))


@pytest.mark.parametrize("field", ["total", "date"])
def test_writing_beside_an_amount_or_date_goes_to_review(field) -> None:
    pdf = make_invoice(1000).pdf
    changed = draw(pdf, write_below(value_box(pdf, field)))
    assert f"{field}:pen_mark" in reasons(changed)
    check = process_bytes(changed, SETTINGS, None).text_layer_check
    assert check["pen_marks"][field] == "beside"


def test_a_mark_on_a_later_page_of_the_document_is_found() -> None:
    from documind.synth.multipage import make_long_invoice

    pdf = make_long_invoice(48004, 2).pdf
    [result] = process_all(pdf, SETTINGS, None, verify_text_layer=False)
    x = result.extraction
    [box, *_] = [e.box for e in x.fields["total"].evidence if e.role == "value"]
    height = x.page_size[1] / 2
    assert box.y0 > height  # the total stands on page 2
    local = BBox(box.x0, box.y0 - height, box.x1, box.y1 - height)
    changed = draw(pdf, cross_out(local.normalized(x.page_size[0], height)), page_index=1)
    [marked] = process_all(changed, SETTINGS, None)
    assert "total:pen_mark" in marked.extraction.decision.reasons


def test_rules_boxes_and_shading_around_a_value_are_not_a_pen() -> None:
    pdf = make_invoice(1000).pdf
    box = value_box(pdf, "total")

    def table(page, w, h):
        x0, x1, y0, y1 = box.x0 * w - 8, box.x1 * w + 8, h - box.y1 * h - 4, h - box.y0 * h + 4
        stroke(page, [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], 0.7)  # a cell
        stroke(page, [(x0, y0 - 6), (x1, y0 - 6), (x1, y0 - 16), (x0, y0 - 16), (x0, y0 - 6)], 0.7)
        stroke(page, [(40, y0 - 2), (w - 40, y0 - 2)], 0.7)  # a rule across the page

    assert reasons(draw(pdf, table)) == ()


def test_a_drawing_note_anywhere_on_the_page_goes_to_review() -> None:
    def note(page, w, h):
        annotation = raw.FPDFPage_CreateAnnot(page, raw.FPDF_ANNOT_INK)
        rect = raw.FS_RECTF(50, 60, 150, 40)
        raw.FPDFAnnot_SetRect(annotation, rect)
        raw.FPDFPage_CloseAnnot(annotation)

    changed = draw(make_invoice(1000).pdf, note)
    [(kind, box)] = open_page(changed, 0, 100).annotations
    assert kind == "ink"
    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(changed)
        width, height = document[0].get_size()
        document.close()
    where = (box.x0 * width, box.x1 * width, (1 - box.y1) * height, (1 - box.y0) * height)
    assert where == pytest.approx((50, 150, 40, 60), abs=0.1)
    assert reasons(changed) == ("drawing_notes_on_page",)


def test_a_page_of_text_alone_is_not_rendered_twice() -> None:
    assert open_page(make_invoice(1000).pdf, 0, 100).art is None


def test_on_a_searchable_scan_only_ink_without_a_word_counts() -> None:
    """The page is an image: all its print is "art". Printed words are not marks; writing is."""
    art = np.full((400, 600), 255, np.uint8)
    words = [BBox(50 + 120 * k, 100, 130 + 120 * k, 120) for k in range(4)]
    for b in words:
        art[int(b.y0) + 3 : int(b.y1) - 3, int(b.x0) : int(b.x1) : 5] = 0
        art[int(b.y0) + 3 : int(b.y1) - 3, int(b.x0) + 1 : int(b.x1) : 5] = 0
    values = [("total", words[1])]
    assert marks.marked(art, words, values) == {}
    for k in range(20):
        art[132 + k, 180 + k : 184 + k] = 0  # a slanted stroke below the value
    assert marks.marked(art, words, values) == {"total": "beside"}


def places(pdf: bytes) -> list[dict]:
    return process_bytes(pdf, SETTINGS, None).text_layer_check["mark_boxes"]


def test_the_reviewer_is_shown_where_each_mark_is() -> None:
    pdf = make_invoice(1000).pdf
    box = value_box(pdf, "total")
    [crossed, written] = places(draw(draw(pdf, cross_out(box)), write_below(box)))
    assert crossed["kind"] == "crossed" and crossed["fields"][0] == "total"
    b = crossed["bbox"]
    assert b["x0"] <= box.x0 and b["x1"] >= box.x1 and b["y0"] <= box.y0 and b["y1"] >= box.y1
    assert b["y1"] - b["y0"] < 3 * (box.y1 - box.y0)  # around the value, not half the page
    assert written["kind"] == "beside" and "total" in written["fields"]
    w = written["bbox"]
    # All three digits (about 28 points wide), below the printed value.
    assert w["y0"] >= box.y1 and 20 / 612 < w["x1"] - w["x0"] < 40 / 595
    assert abs(w["x0"] - box.x0) < 0.02


def test_every_flagged_value_has_a_mark_to_show() -> None:
    for seed in (1000, 1003, 1007):
        pdf = make_invoice(seed).pdf
        for field in ("total", "date"):
            box = value_box(pdf, field)
            for how in (cross_out(box), write_below(box)):
                result = process_bytes(draw(pdf, how), SETTINGS, None).text_layer_check
                shown = {name for m in result["mark_boxes"] for name in m["fields"]}
                assert shown == set(result["pen_marks"])


def test_a_mark_on_page_two_is_shown_on_page_two() -> None:
    from documind.synth.multipage import make_long_invoice

    def note(page, w, h):
        annotation = raw.FPDFPage_CreateAnnot(page, raw.FPDF_ANNOT_INK)
        raw.FPDFAnnot_SetRect(annotation, raw.FS_RECTF(50, h - 40, 150, h - 60))
        raw.FPDFPage_CloseAnnot(annotation)

    [mark] = places(draw(make_long_invoice(48004, 2).pdf, note, page_index=1))
    assert mark["kind"] == "ink" and mark["fields"] == []
    assert 0.5 < mark["bbox"]["y0"] < mark["bbox"]["y1"] < 0.55
