"""Simulate a phone photo of a printed page, with exact ground truth.

The rendered page is placed on a textured table through a homography, as a camera would see
it: distance (`receipt_height_px`, how tall the paper appears), in-plane tilt, and
perspective (the far edge narrower than the near one). Then the paper and the camera degrade
it:
- thermal fading (ink gets lighter);
- uneven lighting;
- fold creases (a dark line plus a brightness step);
- blur, sensor noise, JPEG compression.

Because the homography is known, every ground-truth word box can be mapped into the photo, or
into whatever frame the pipeline produces.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import Affine, BBox, Homography
from documind.synth.degrade import Degradation, degrade


@dataclass(frozen=True, slots=True)
class PhotoConditions:
    name: str
    receipt_height_px: float  # how tall the paper appears in the photo: the distance
    photo_size: tuple[int, int] = (1500, 2000)  # width, height
    tilt_deg: float = 0.0
    perspective: float = 0.0  # 0..0.3: how much narrower the far (top) edge looks
    blur_sigma: float = 0.0  # missed focus
    motion_px: int = 0  # camera shake, streak length in photo pixels
    noise_sigma: float = 3.0
    jpeg_quality: int | None = 85
    fade: float = 0.0  # 0..1: how much lighter the ink has become
    shading: float = 0.0  # 0..1: light falloff from one corner to the other
    folds: int = 0  # horizontal creases
    second_receipt: bool = False  # a second paper beside the first (several receipts, one photo)


@dataclass(frozen=True)
class SyntheticPhoto:
    image: np.ndarray  # the photo, 8-bit grayscale
    page_to_photo: Homography  # rendered-page pixels -> photo pixels
    corners: np.ndarray  # the paper's corners in the photo, clockwise from the top-left

    def boxes_in_frame(self, page_boxes: list[BBox], frame_to_photo: Homography) -> list[BBox]:
        """Map ground-truth boxes (rendered-page pixels) into another frame, for example the
        pipeline's flattened image, given that frame's own mapping onto the photo."""
        page_to_frame = frame_to_photo.inverse() @ self.page_to_photo
        return [page_to_frame.map_box(b)[1] for b in page_boxes]


def photograph(page: np.ndarray, c: PhotoConditions, seed: int = 0) -> SyntheticPhoto:
    rng = np.random.default_rng(seed)
    paper = page.astype(np.float64)
    h_p, w_p = paper.shape
    if c.fade > 0:
        paper = 255 - (255 - paper) * (1 - c.fade)
    rows = np.arange(h_p, dtype=np.float64)[:, None]
    for _ in range(c.folds):
        y = rng.uniform(0.25, 0.75) * h_p
        crease = 1 - 0.35 * np.exp(-(((rows - y) / (0.003 * h_p)) ** 2))
        step = np.where(rows > y, 0.92, 1.0)  # the two halves catch the light differently
        paper = paper * crease * step

    width, height = c.photo_size
    s = c.receipt_height_px / h_p
    if s < 1:
        # A camera integrates light over each sensor pixel; blur before shrinking, or the
        # simulated photo would alias in a way real photos do not.
        paper = cv2.GaussianBlur(paper, (0, 0), 0.5 / s)
    half_w, half_h = w_p * s / 2, h_p * s / 2
    near = np.array([[-half_w, -half_h], [half_w, -half_h], [half_w, half_h], [-half_w, half_h]])
    near[:2, 0] *= 1 - c.perspective  # the top edge is farther away, so it looks shorter
    offset = rng.uniform(-0.05, 0.05, 2) * [width, height]
    place = Affine.translation(width / 2 + offset[0], height / 2 + offset[1]) @ Affine.rotation(
        c.tilt_deg
    )
    corners = place.apply(near)
    page_corners = np.array([[0, 0], [w_p, 0], [w_p, h_p], [0, h_p]], dtype=float)
    to_photo = Homography.from_points(page_corners, corners)

    table = cv2.GaussianBlur(rng.normal(0, 1, (height, width)), (0, 0), 25)
    table = 85 + 20 * table / (np.abs(table).max() + 1e-9)
    warped = cv2.warpPerspective(paper, to_photo.matrix, (width, height), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(
        np.ones_like(paper), to_photo.matrix, (width, height), flags=cv2.INTER_LINEAR
    )
    photo = mask * warped + (1 - mask) * table
    if c.second_receipt:
        # A second, smaller paper in the left margin, with a few printed lines on it.
        x0, x1 = int(0.02 * width), int(0.20 * width)
        y0, y1 = int(0.15 * height), int(0.65 * height)
        photo[y0:y1, x0:x1] = 235
        for y in range(y0 + 30, y1 - 20, 28):
            photo[y : y + 6, x0 + 15 : x1 - 40] = 60
    if c.shading > 0:
        xs, ys = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
        angle = rng.uniform(0, 2 * math.pi)
        ramp = np.cos(angle) * xs + np.sin(angle) * ys
        ramp = (ramp - ramp.min()) / (ramp.max() - ramp.min())
        photo = photo * (1 - c.shading * ramp)
    photo = np.clip(photo, 0, 255).astype(np.uint8)
    photo = degrade(
        photo,
        Degradation(
            c.name,
            blur_sigma=c.blur_sigma,
            motion_px=c.motion_px,
            motion_angle_deg=float(rng.uniform(0, 180)),
            noise_sigma=c.noise_sigma,
            jpeg_quality=c.jpeg_quality,
        ),
        seed=seed,
    )
    return SyntheticPhoto(photo, to_photo, corners)
