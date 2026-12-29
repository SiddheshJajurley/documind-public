"""Find a document (a receipt, an invoice) in a photo and flatten it.

A phone photo shows the paper at an angle, on a table, often small in the frame. Before OCR:

1. **Find the paper.** Paper is brighter than most tables, so Otsu thresholding separates it.
   A morphological closing fills the holes that the text leaves in that mask. The largest
   bright region is taken as the document.
2. **Find its four corners.** Simplify the region's outline to a polygon (Douglas-Peucker,
   `approxPolyDP`) at increasing tolerances until it has 4 corners. If it never does (a torn
   edge, a fold, a curled corner), fall back to the smallest rotated rectangle around it.
3. **Flatten it.** Map the four corners to an upright rectangle with a homography and resample.
   The output keeps the photo's own resolution (the rectangle's sides are the corner-to-corner
   distances measured in the photo), so the measured text height still says how much detail
   the camera really captured. Enlarging for OCR happens later, in the views.

`Rectified.to_source` maps every pixel of the flat image back onto the original photo, so
evidence boxes can always be drawn on the photo the user actually took.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import Homography

WORKING_SIZE = 1000  # detection runs on a copy whose longer side is at most this many pixels


@dataclass(frozen=True, slots=True)
class DocumentRegion:
    corners: np.ndarray  # shape (4, 2), photo pixels, clockwise from the top-left
    area_fraction: float  # share of the photo the document covers
    method: str  # "quad": four clean corners; "min_rect": rotated-rectangle fallback
    # A corner on the photo's edge means part of the paper may be outside the frame, so line
    # items or the total could be missing: such a photo must never be accepted silently.
    touches_border: bool = False
    # Other paper-like regions at least 15% the size of this one: probably several receipts
    # in one photo. Only the largest is read, so a person must confirm it is the right one.
    # Deliberately low: a second receipt can be much smaller than the first (a test case was
    # 26%), and a false alarm costs only a review.
    competing_regions: int = 0


@dataclass(frozen=True)
class Rectified:
    image: np.ndarray  # the flattened document, 8-bit grayscale
    to_source: Homography  # flattened-image pixels -> photo pixels
    region: DocumentRegion | None  # None: no outline found, the whole photo is used as is
    rotation: int = 0  # degrees the flattened image was turned clockwise to make text upright


def rotate_clockwise(flat: Rectified, degrees: int) -> Rectified:
    """Turn the flattened image by a multiple of 90 degrees, keeping the map to the photo exact.

    Rotating by 90 degrees just permutes pixels, so the inverse map is exact. For an image W
    wide and H tall, turned 90 degrees clockwise, the new pixel (u, v) came from (v, H - u).
    """
    degrees %= 360
    if degrees == 0:
        return flat
    height, width = flat.image.shape
    codes = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    back = {  # rotated pixels -> unrotated pixels
        90: [[0, 1, 0], [-1, 0, height], [0, 0, 1]],
        180: [[-1, 0, width], [0, -1, height], [0, 0, 1]],
        270: [[0, -1, width], [1, 0, 0], [0, 0, 1]],
    }
    if degrees not in codes:
        raise ValueError("rotation must be a multiple of 90 degrees")
    rotated = cv2.rotate(flat.image, codes[degrees])
    to_source = flat.to_source @ Homography(np.array(back[degrees], dtype=float))
    return Rectified(rotated, to_source, flat.region, (flat.rotation + degrees) % 360)


def order_corners(points: np.ndarray) -> np.ndarray:
    """Order 4 points clockwise starting from the top-left, whatever order they came in.

    Sorting by angle around the centre gives the clockwise order (y points down); the corner
    with the smallest x + y is the top-left.
    """
    pts = np.asarray(points, dtype=float).reshape(4, 2)
    center = pts.mean(axis=0)
    clockwise = pts[np.argsort(np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0]))]
    return np.roll(clockwise, -int(np.argmin(clockwise.sum(axis=1))), axis=0)


def find_document(gray: np.ndarray, min_area_fraction: float = 0.03) -> DocumentRegion | None:
    """The document's outline, or None when there is no distinct page (for example a scan,
    where the paper fills the whole image)."""
    height, width = gray.shape
    scale = min(1.0, WORKING_SIZE / max(height, width))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(small, (5, 5), 0)
    _, mask = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    areas = sorted((cv2.contourArea(c) for c in contours), reverse=True)
    outline = max(contours, key=cv2.contourArea)
    area_fraction = areas[0] / float(small.shape[0] * small.shape[1])
    if not (min_area_fraction <= area_fraction <= 0.97):
        return None
    competing = sum(1 for a in areas[1:] if a >= 0.15 * areas[0])

    perimeter = cv2.arcLength(outline, closed=True)
    method, quad = "min_rect", None
    for tolerance in (0.01, 0.02, 0.03, 0.05):
        approx = cv2.approxPolyDP(outline, tolerance * perimeter, closed=True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            method, quad = "quad", approx.reshape(4, 2).astype(float)
            break
    if quad is None:
        quad = cv2.boxPoints(cv2.minAreaRect(outline)).astype(float)
    margin = 3  # pixels of the working copy
    x, y, w, h = cv2.boundingRect(outline)
    touches = x <= margin or y <= margin or x + w >= small.shape[1] - margin
    touches = touches or y + h >= small.shape[0] - margin
    return DocumentRegion(
        order_corners(quad / scale), round(area_fraction, 4), method, bool(touches), competing
    )


def rectify(gray: np.ndarray, region: DocumentRegion | None) -> Rectified:
    if region is None:
        return Rectified(gray, Homography(np.eye(3)), None)
    tl, tr, br, bl = region.corners
    width = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    height = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    flat_corners = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=float)
    to_source = Homography.from_points(flat_corners, region.corners)
    image = cv2.warpPerspective(
        gray,
        to_source.inverse().matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return Rectified(image, to_source, region)
