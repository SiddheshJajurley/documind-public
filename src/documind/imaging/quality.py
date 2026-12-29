"""Measure what is wrong with a page image before deciding how to fix it.

Five cheap signals, each with a known weakness:

- **sharpness**: variance of the Laplacian (a second-derivative filter that responds to edges).
  Blur removes edges, so the variance drops. Weakness: it also depends on how much text is on
  the page and on resolution, so thresholds must be set per resolution band, not universally.
- **noise_sigma**: Immerkaer's estimator (1996). It filters the image with a kernel that
  cancels smooth content and linear edges, so what remains is mostly noise. Weakness: dense,
  very small text partly survives the filter and reads as noise.
- **contrast**: mean paper brightness minus mean ink brightness, after Otsu splits the pixels
  into the two classes. Faded print and grey paper score low. (The first version used the
  plain standard deviation of gray levels. That is low on *every* clean page, because most
  of a page is white paper, so it flagged all pages as faded; experiment E15.)
- **text_height_px**: median height of character-sized dark blobs, in this image's own pixels.
  It is the best single measure of how much detail was captured. Small text is the main reason
  to enlarge, but enlarging cannot add detail the camera never recorded. Weakness: blobs mix
  lowercase, capitals and digits, so it is a relative measure; the useful thresholds come
  from experiment E16, not from a rule of thumb.
- **illumination_range**: how much the paper's own brightness varies across the page, from a
  heavily median-blurred copy (the blur erases text and keeps the background). Shadows and
  light falloff make it large. Weakness: large dark areas (a logo, a photo) also raise it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

_NOISE_KERNEL = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float64)


@dataclass(frozen=True, slots=True)
class ImageQuality:
    width: int
    height: int
    sharpness: float
    noise_sigma: float
    contrast: float
    text_height_px: float | None  # None when no character-like blobs were found
    illumination_range: float = 0.0  # gray levels between the darkest and brightest paper

    @property
    def relative_sharpness(self) -> float:
        """Sharpness divided by contrast squared. Fading scales every edge by the same factor,
        and the Laplacian's variance by that factor squared, so the ratio isolates blur."""
        return self.sharpness / (self.contrast**2) if self.contrast > 0 else 0.0


def measure_quality(gray: np.ndarray) -> ImageQuality:
    if gray.ndim != 2 or gray.dtype != np.uint8:
        raise ValueError("expected an 8-bit grayscale image")
    height, width = gray.shape
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    return ImageQuality(
        width=width,
        height=height,
        sharpness=sharpness,
        noise_sigma=_noise_sigma(gray),
        contrast=_ink_contrast(gray),
        text_height_px=_median_text_height(gray),
        illumination_range=_illumination_range(gray),
    )


def estimate_background(gray: np.ndarray) -> np.ndarray:
    """The paper without the text: a median blur over a window much larger than a text line.

    Computed on a quarter-size copy for speed, then enlarged back to full size.
    """
    height, width = gray.shape
    small = cv2.resize(
        gray, (max(width // 4, 1), max(height // 4, 1)), interpolation=cv2.INTER_AREA
    )
    window = max(3, min(51, (min(small.shape) // 2) | 1))
    background = cv2.medianBlur(small, window)
    return cv2.resize(background, (width, height), interpolation=cv2.INTER_LINEAR)


def _ink_contrast(gray: np.ndarray) -> float:
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    ink, paper = gray[gray <= threshold], gray[gray > threshold]
    if ink.size == 0 or paper.size == 0:
        return 0.0
    return float(paper.mean() - ink.mean())


def _illumination_range(gray: np.ndarray) -> float:
    background = estimate_background(gray)
    return float(np.percentile(background, 95) - np.percentile(background, 5))


def _noise_sigma(gray: np.ndarray) -> float:
    """Immerkaer, 'Fast Noise Variance Estimation', CVIU 64(2), 1996."""
    height, width = gray.shape
    if height < 3 or width < 3:
        return 0.0
    response = cv2.filter2D(gray.astype(np.float64), -1, _NOISE_KERNEL)[1:-1, 1:-1]
    return float(math.sqrt(math.pi / 2) * np.abs(response).sum() / (6 * (width - 2) * (height - 2)))


def _median_text_height(gray: np.ndarray) -> float | None:
    # Otsu picks the threshold that best separates ink from paper; INV makes ink the foreground.
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    heights = []
    for i in range(1, count):  # label 0 is the background
        w, h, area = (
            stats[i, cv2.CC_STAT_WIDTH],
            stats[i, cv2.CC_STAT_HEIGHT],
            stats[i, cv2.CC_STAT_AREA],
        )
        # Keep blobs shaped like characters: not specks, not lines, not huge regions.
        if 4 <= h <= 200 and area >= 6 and 0.1 <= w / h <= 3.0:
            heights.append(h)
    return float(np.median(heights)) if len(heights) >= 5 else None
