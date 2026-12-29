"""Simulate bad scans and phone photos, keeping the page geometry known.

None of these moves text around (no skew or warping), so ground-truth boxes stay valid. Only
`scale` changes the image size, and callers scale the boxes by the same factor.
Order of operations, roughly as in a camera: optics blur, sampling (resolution), sensor noise,
then compression.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True, slots=True)
class Degradation:
    name: str
    blur_sigma: float = 0.0  # Gaussian blur (missed focus), in pixels of the input image
    motion_px: int = 0  # motion blur: length of the camera shake streak, in pixels
    motion_angle_deg: float = 0.0  # direction of the shake; 0 = horizontal
    scale: float = 1.0  # < 1 lowers the resolution (200 DPI * 0.5 = 100 DPI)
    noise_sigma: float = 0.0  # additive Gaussian noise, in gray levels
    jpeg_quality: int | None = None  # 1..100; None = no compression


def motion_kernel(length: int, angle_deg: float) -> np.ndarray:
    """A line of equal weights: every point is smeared along the direction of the shake."""
    size = length if length % 2 else length + 1
    kernel = np.zeros((size, size), dtype=np.float32)
    kernel[size // 2, (size - length) // 2 : (size - length) // 2 + length] = 1.0
    turn = cv2.getRotationMatrix2D((size / 2 - 0.5, size / 2 - 0.5), angle_deg, 1.0)
    kernel = cv2.warpAffine(kernel, turn, (size, size))
    return kernel / kernel.sum()


def degrade(gray: np.ndarray, d: Degradation, seed: int = 0) -> np.ndarray:
    out = gray
    if d.blur_sigma > 0:
        out = cv2.GaussianBlur(out, (0, 0), d.blur_sigma)
    if d.motion_px > 1:
        out = cv2.filter2D(out, -1, motion_kernel(d.motion_px, d.motion_angle_deg))
    if d.scale != 1.0:
        out = cv2.resize(out, None, fx=d.scale, fy=d.scale, interpolation=cv2.INTER_AREA)
    if d.noise_sigma > 0:
        noise = np.random.default_rng(seed).normal(0.0, d.noise_sigma, out.shape)
        out = np.clip(out.astype(np.float64) + noise, 0, 255).astype(np.uint8)
    if d.jpeg_quality is not None:
        ok, encoded = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, d.jpeg_quality])
        if not ok:
            raise RuntimeError("JPEG encoding failed")
        out = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
    return out
