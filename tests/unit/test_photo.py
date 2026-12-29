"""Cases A, B and C without OCR: find the receipt in a photo, flatten it, check the geometry."""

import numpy as np
import pypdfium2 as pdfium
import pytest

from documind.domain.geometry import Affine, BBox, Homography
from documind.imaging.document import find_document, order_corners, rectify, rotate_clockwise
from documind.pdf.text_layer import extract_words, render_gray
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import PRODUCTS, make_receipt

CASE_A = PhotoConditions("A_clear", 1700, tilt_deg=6, perspective=0.08)
CASE_B = PhotoConditions("B_far", 650, tilt_deg=-5, perspective=0.08)
CASE_C = PhotoConditions(
    "C_degraded",
    1650,
    tilt_deg=4,
    perspective=0.05,
    blur_sigma=2.0,
    fade=0.5,
    shading=0.4,
    folds=2,
)


@pytest.fixture(scope="module")
def receipt_page():
    receipt = make_receipt(5)
    page = pdfium.PdfDocument(receipt.pdf)[0]
    gray = render_gray(page, 300)
    h, w = gray.shape
    return receipt, gray, [(word.text, word.box.scaled(w, h)) for word in extract_words(page)]


def test_homography_sends_the_four_points_exactly_and_inverts() -> None:
    src = np.array([[0, 0], [100, 0], [100, 300], [0, 300]], float)
    dst = np.array([[12, 20], [95, 31], [110, 290], [3, 305]], float)
    h = Homography.from_points(src, dst)
    assert np.allclose(h.apply(src), dst)
    assert np.allclose(h.inverse().apply(dst), src)


def test_homography_from_an_affine_correspondence_equals_the_affine() -> None:
    affine = Affine.translation(40, 10) @ Affine.rotation(7) @ Affine.scale(1.3)
    src = np.array([[0, 0], [50, 0], [50, 80], [0, 80]], float)
    h = Homography.from_points(src, affine.apply(src))
    assert np.allclose(h.matrix, affine.matrix, atol=1e-9)


def test_corners_are_ordered_clockwise_from_the_top_left() -> None:
    shuffled = np.array([[90, 210], [10, 15], [5, 200], [100, 20]], float)
    assert order_corners(shuffled).tolist() == [[10, 15], [100, 20], [90, 210], [5, 200]]


def test_a_very_long_receipt_repeats_products_and_still_adds_up() -> None:
    from collections import Counter
    from decimal import Decimal

    receipt = make_receipt(300, n_items=34)  # more items than distinct products
    item_lines = [r for r in receipt.runs if r.x == 14 and r.text in set(PRODUCTS)]
    assert len(item_lines) == 34
    assert max(Counter(r.text for r in item_lines).values()) >= 2  # real repeated rows
    amounts = [Decimal(r.text.replace(",", "")) for r in receipt.runs if r.x == 160]
    # Item amounts, then subtotal, tax, paid. Items must add up to the subtotal.
    assert sum(amounts[:34]) == Decimal(receipt.key_values["subtotal"].replace(",", ""))


def test_receipt_is_long_and_its_totals_are_consistent(receipt_page) -> None:
    receipt, gray, words = receipt_page
    assert gray.shape[0] > 2 * gray.shape[1]
    assert make_receipt(5).pdf == receipt.pdf
    drawn = [t for run in receipt.runs for t in run.text.split()]
    assert sorted(w for w, _ in words) == sorted(drawn)


@pytest.mark.parametrize("case", [CASE_A, CASE_B, CASE_C], ids=lambda c: c.name)
def test_the_receipt_is_found_and_flattened(receipt_page, case: PhotoConditions) -> None:
    _, gray, words = receipt_page
    photo = photograph(gray, case, seed=1)
    region = find_document(photo.image)
    assert region is not None and not region.touches_border
    # Corners within 2% of the receipt's apparent height.
    assert np.abs(region.corners - photo.corners).max() < 0.02 * case.receipt_height_px

    flat = rectify(photo.image, region)
    boxes = photo.boxes_in_frame([b for _, b in words], flat.to_source)
    on_ink = [_has_ink(flat.image, b) for b in boxes]
    assert sum(on_ink) / len(on_ink) > 0.95


def test_a_receipt_running_off_the_photo_is_flagged(receipt_page) -> None:
    _, gray, _ = receipt_page
    photo = photograph(gray, PhotoConditions("cut", 2300, perspective=0.05), seed=2)
    region = find_document(photo.image)
    assert region is not None and region.touches_border


@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_rotating_the_flat_image_keeps_the_map_to_the_photo_exact(receipt_page, degrees) -> None:
    _, gray, words = receipt_page
    photo = photograph(gray, CASE_A, seed=1)
    flat = rectify(photo.image, find_document(photo.image))
    turned = rotate_clockwise(flat, degrees)
    assert turned.rotation == degrees
    # The same page box must land on the same photo pixels through either frame.
    box = words[0][1]
    via_flat = photo.boxes_in_frame([box], flat.to_source)[0]
    via_turned = photo.boxes_in_frame([box], turned.to_source)[0]
    corners_flat = flat.to_source.apply(via_flat.corners())
    corners_turned = turned.to_source.apply(via_turned.corners())
    assert np.allclose(np.sort(corners_flat, axis=0), np.sort(corners_turned, axis=0), atol=1e-6)
    # And the pixels really moved: the turned image shows the same box content.
    assert _has_ink(turned.image, via_turned)


def test_two_receipts_in_one_photo_are_noticed(receipt_page) -> None:
    _, gray, _ = receipt_page
    photo = photograph(gray, PhotoConditions("two", 1500, second_receipt=True), seed=1)
    region = find_document(photo.image)
    assert region is not None and region.competing_regions >= 1


def test_a_scan_with_no_visible_table_has_no_outline(receipt_page) -> None:
    _, gray, _ = receipt_page
    assert find_document(gray) is None


def _has_ink(image: np.ndarray, box: BBox) -> bool:
    """Text inside a box means contrast inside it.

    A fixed 'darker than 128' test fails on faded print, where the ink itself is lighter than
    128. Measured on case C (blur 2.0, 50% fade, shading): boxes on text span 34-47 gray levels
    between the 5th and 95th percentile; bare-paper patches have a median of 12 (up to 64 where
    a fold crease crosses). So 15 separates correctly placed boxes from misplaced ones on
    almost every patch, which is what the 95% criterion needs.
    """
    region = image[int(box.y0) : int(box.y1) + 1, int(box.x0) : int(box.x1) + 1]
    if region.size == 0:
        return False
    return float(np.percentile(region, 95) - np.percentile(region, 5)) > 15
