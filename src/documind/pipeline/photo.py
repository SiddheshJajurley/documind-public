"""Photo of a receipt or invoice -> flattened, upright page -> multi-view OCR -> verdict.

    region   = find_document(photo)          where is the paper? (cut off? several?)
    flat     = rectify(photo, region)         perspective correction at native resolution
    flat     = rotate_clockwise(flat, ...)    sideways or upside-down receipts, via Tesseract OSD
    page     = read_page(flat.image, ...)     quality-driven views + consensus (ADR-0023)
    verdict  = assess_readability(...)        accept / human_review / retake_photo

Word boxes in `page` are in the flattened, rotated image's pixels; `flat.to_source` maps
them onto the original photo.

**An image that is a scan, not a photo** (bench-real, ADR-0046): a page render or flatbed scan
has no background, so "find the paper's outline" fails or calls it cut off, and the photo was
sent back for a retake. An image whose border band is almost all white paper (`looks_scanned`:
at least SCAN_WHITE_SHARE of it) is read as a scanned page instead: no outline, no rectification,
no cut-off check. Measured on bench-real dev and our synthetic photos: 50/50 FATURA renders and
1/100 CORD receipts (a flatbed scan) pass, 0/45 synthetic photos. A low-resolution scan (text
under SCAN_TARGET_TEXT_PX) is enlarged, at most MAX_UPSCALE times, and read again.

**Cut off is judged by the text, not the paper** (docs/ACCURATE_LIGHT_DESIGN.md, fix 1). A
receipt held close to the camera often touches the frame with a white margin around its text:
nothing is lost. It is cut off only when the paper touches the frame **and** either a word lies
within EDGE_TEXT_MARGIN of the frame's edge (`text_at_edge`), or there is ink on the paper in that
band (`ink_at_edge`): a store name cut through at the top leaves letter fragments OCR cannot read
as words (synthetic "cut" photo, seed 3), or the frame cuts one of the receipt's **ends** (top or
bottom, upright) with less than END_MARGIN_LINES text lines of blank paper before the first text
(`end_cut`): there, whole lines can vanish between two lines of print with no fragment left (seed
9 lost its store name so). The sides can only lose characters, which the ink shows. Downstream,
a missing total is a required field and missing items break the item sum: both mean review.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import Homography
from documind.imaging.document import Rectified, find_document, rectify, rotate_clockwise
from documind.imaging.views import ViewSpec
from documind.ocr.base import OcrEngine
from documind.ocr.multiview import PageReading, read_page
from documind.ocr.readability import ReadabilityPolicy, ReadabilityReport, assess_readability

# Tesseract wants a resolution; a photo has none. 300 is a neutral value that avoids
# Tesseract's 70 DPI fallback; the measured text height, not this number, drives decisions.
PHOTO_DPI = 300
# Below this OSD confidence the orientation guess is ignored. A starting point: in the Phase 0
# spike a correct guess on a clean page scored 9.84; E16 measures more.
MIN_ORIENTATION_CONFIDENCE = 2.0
SCAN_BORDER = 0.02  # the outer band, as a share of the shorter side
SCAN_PAPER = 225  # gray level of white paper
SCAN_WHITE_SHARE = 0.90  # bench-real dev: FATURA renders 0.937-0.992, photos 0.000-0.006
SCAN_TARGET_TEXT_PX = 16.0  # enlarge a scan whose text is smaller than this
EDGE_TEXT_MARGIN = 0.015  # a word this close to the frame (share of the shorter side) is cut
INK_BELOW_PAPER = 80  # gray levels darker than the paper's median: ink
INK_SHARE = 0.002  # this share of the paper band at the frame's edge in ink: something is cut
END_MARGIN_LINES = 2.0  # blank paper needed between a cut receipt end and its first text
MAX_UPSCALE = 3.0


def looks_scanned(gray: np.ndarray) -> bool:
    """A page with no background around it: its border band is white paper."""
    h, w = gray.shape
    b = max(2, int(SCAN_BORDER * min(h, w)))
    band = np.concatenate(
        [gray[:b].ravel(), gray[-b:].ravel(), gray[:, :b].ravel(), gray[:, -b:].ravel()]
    )
    return float((band >= SCAN_PAPER).mean()) >= SCAN_WHITE_SHARE


def text_at_edge(words, flat: Rectified, shape: tuple[int, ...]) -> bool:
    """Does any read word lie at the photo's edge (in the photo's own pixels)?"""
    h, w = shape[:2]
    m = max(4.0, EDGE_TEXT_MARGIN * min(h, w))
    for word in words:
        _, box = flat.to_source.map_box(word.box)
        if box.x0 <= m or box.y0 <= m or box.x1 >= w - m or box.y1 >= h - m:
            return True
    return False


def ink_at_edge(gray: np.ndarray, region) -> bool:
    """Ink on the paper within EDGE_TEXT_MARGIN of the frame: printed matter cut by the edge."""
    h, w = gray.shape[:2]
    m = max(4, int(EDGE_TEXT_MARGIN * min(h, w)))
    paper = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(paper, np.round(region.corners).astype(np.int32), 1)
    paper = cv2.erode(paper, np.ones((5, 5), np.uint8)).astype(bool)  # not the paper's own edge
    if not paper.any():
        return False
    band = np.zeros((h, w), bool)
    band[:m, :] = band[-m:, :] = band[:, :m] = band[:, -m:] = True
    edge = paper & band
    if edge.sum() < 50:
        return False
    ink = gray[edge] < np.median(gray[paper]) - INK_BELOW_PAPER
    return float(ink.mean()) > INK_SHARE


def end_cut(words, flat: Rectified, shape: tuple[int, ...]) -> bool:
    """Does the frame cut the upright receipt's top or bottom without a blank margin before the
    text? `words` are in the flat (upright) image's pixels."""
    if not words:
        return False
    fh, fw = flat.image.shape[:2]
    h, w = shape[:2]
    m = max(4.0, EDGE_TEXT_MARGIN * min(h, w))
    heights = sorted(word.box.height for word in words)
    line = heights[len(heights) // 2]
    top = min(word.box.y0 for word in words)
    bottom = fh - max(word.box.y1 for word in words)
    for edge_y, gap in ((0.0, top), (float(fh), bottom)):
        x, y = flat.to_source.apply(np.array([[fw / 2, edge_y]], dtype=float))[0]
        on_frame = x <= m or y <= m or x >= w - m or y >= h - m
        if on_frame and gap < END_MARGIN_LINES * line:
            return True
    return False


def _enlarged(flat: Rectified, factor: float) -> Rectified:
    image = cv2.resize(flat.image, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    # Enlarged pixels -> flattened pixels (divide by the factor) -> the source, as before.
    to_source = Homography(flat.to_source.matrix @ np.diag([1 / factor, 1 / factor, 1.0]))
    return Rectified(image, to_source, flat.region, flat.rotation)


@dataclass(frozen=True)
class PhotoResult:
    rectified: Rectified
    page: PageReading
    readability: ReadabilityReport
    orientation_confidence: float | None  # None: the engine could not decide
    scanned: bool = False  # read as a scanned page, not a photo (`looks_scanned`)


def read_photo(
    photo: np.ndarray,
    engine: OcrEngine,
    views: Sequence[ViewSpec] | None = None,
    policy: ReadabilityPolicy | None = None,
    voters: Sequence[OcrEngine] = (),
    voter_weight: float = 1.0,
) -> PhotoResult:
    scanned = looks_scanned(photo)
    region = None if scanned else find_document(photo)
    flat = rectify(photo, region)

    orientation_confidence = None
    detect = getattr(engine, "detect_orientation", None)
    if detect is not None:
        orientation = detect(flat.image, PHOTO_DPI)
        if orientation is not None:
            orientation_confidence = orientation.confidence
            if orientation.confidence >= MIN_ORIENTATION_CONFIDENCE:
                flat = rotate_clockwise(flat, orientation.rotate_clockwise)

    page = read_page(
        flat.image, engine, dpi=PHOTO_DPI, views=views, voters=voters, voter_weight=voter_weight
    )
    height = page.quality.text_height_px
    if scanned and height and height < SCAN_TARGET_TEXT_PX:
        flat = _enlarged(flat, min(MAX_UPSCALE, SCAN_TARGET_TEXT_PX / height))
        page = read_page(
            flat.image, engine, dpi=PHOTO_DPI, views=views, voters=voters,
            voter_weight=voter_weight,
        )  # fmt: skip
    flags = []
    if region is None and not scanned:
        flags.append("document_outline_not_found")
    elif region is not None and region.competing_regions:
        flags.append("multiple_documents")
    verdict = assess_readability(
        page.quality.text_height_px,
        page.words,
        policy,
        document_cut_off=region is not None
        and region.touches_border
        and (
            text_at_edge(page.words, flat, photo.shape)
            or ink_at_edge(photo, region)
            or end_cut(page.words, flat, photo.shape)
        ),
        review_flags=flags,
        unreadable_marks=len(page.recovery.unreadable),
        relative_sharpness=page.quality.relative_sharpness,
    )
    return PhotoResult(flat, page, verdict, orientation_confidence, scanned)
