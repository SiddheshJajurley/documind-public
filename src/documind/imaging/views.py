"""Views: several processed versions of one page, each read independently by OCR.

One version of a page is rarely best for every word. Enlarging helps tiny digits; sharpening
helps blur; binarizing helps faded print but can break thin strokes. Instead of guessing one
preprocessing recipe, we produce a few views and let the consensus step (ocr/consensus.py)
decide word by word.

Every view records `to_canonical`: the transform from its pixels back to the input image's
pixels. That is what lets words from different views be compared at all.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import Affine
from documind.imaging.quality import ImageQuality, estimate_background


@dataclass(frozen=True, slots=True)
class ViewSpec:
    name: str
    psm: int = 3  # Tesseract page segmentation mode: 3 = automatic layout, 11 = sparse text
    upscale: float = 1.0
    sharpen: float = 0.0  # unsharp-mask strength; 0 = off
    denoise: bool = False
    clahe: bool = False  # local contrast equalization
    binarize: bool = False  # adaptive (local) threshold to pure black and white
    flatten: bool = False  # divide out the paper's background brightness (shadows, falloff)
    # Global threshold (Otsu) after a light blur. Faint, thin ink that the engine's own
    # thresholding loses next to a few dark specks comes out clean (photo rcp-photo-1100).
    otsu: bool = False
    weight: float = 1.0  # prior trust in this view's vote


@dataclass(frozen=True, slots=True)
class View:
    spec: ViewSpec
    image: np.ndarray  # uint8 grayscale
    to_canonical: Affine  # view pixel coordinates -> input image pixel coordinates


BASE = ViewSpec("base")
SPARSE = ViewSpec("sparse", psm=11)
UPSCALED = ViewSpec("up2", upscale=2.0)
UPSCALED_SHARP = ViewSpec("up2_sharp", upscale=2.0, sharpen=1.0)
UPSCALED_SPARSE = ViewSpec("up2_sparse", upscale=2.0, psm=11)
CONTRAST_BINARY = ViewSpec("clahe_bin", clahe=True, binarize=True)
DENOISED = ViewSpec("denoise", denoise=True)
FLATTENED = ViewSpec("flatten", flatten=True)
OTSU = ViewSpec("otsu", otsu=True)
OTSU_SPARSE = ViewSpec("otsu_sparse", otsu=True, psm=11)
# Experiment E21 decides whether the two Otsu views are planned for every page.
ADD_OTSU_VIEWS = False

ALL_VIEWS = (
    BASE,
    SPARSE,
    UPSCALED,
    UPSCALED_SHARP,
    UPSCALED_SPARSE,
    CONTRAST_BINARY,
    DENOISED,
    FLATTENED,
)

# Thresholds for plan_views, set from measurements on one 200 DPI synthetic invoice
# (clean / blur 2.0 / noise+JPEG / 50% and 70% faded; recorded in the E15 README).
# They are starting points to re-check on the benchmark, not universal constants.
SMALL_TEXT_PX = 18.0
# Sharpness divided by contrast squared, so fading alone does not look like blur:
# clean 0.0083, 50% faded 0.0083, blur 2.0 0.00037. (Raw sharpness: clean 393, faded 98.)
BLURRY_RELATIVE_SHARPNESS = 0.003
NOISY_SIGMA = 1.0  # clean 0.20; noise 20 + JPEG 35: 1.92 (JPEG hides much of the noise)
LOW_CONTRAST = 120.0  # paper minus ink brightness: clean 217, 50% faded 109, 70% faded 65
UNEVEN_LIGHTING = 40.0  # gray levels between the darkest and brightest paper
TARGET_TEXT_PX = 28.0  # enlarge small text towards this height
MAX_ENLARGEMENT = 4.0


def enlargement_for(quality: ImageQuality) -> float:
    """How much to enlarge: towards TARGET_TEXT_PX, between 2x and 4x, in steps of 0.5.

    A distant photo of a long receipt can have text 6-10 px tall; a fixed 2x would leave it
    far below the target. Above 4x the image grows 16-fold in pixels while adding no detail.
    """
    if quality.text_height_px is None:
        return 2.0
    factor = round(2 * TARGET_TEXT_PX / quality.text_height_px) / 2
    return float(min(MAX_ENLARGEMENT, max(2.0, factor)))


def plan_views(quality: ImageQuality) -> tuple[ViewSpec, ...]:
    """Choose views from the measured quality, so clean pages stay cheap (2 OCR passes)."""
    views = [BASE, SPARSE]
    small = quality.text_height_px is not None and quality.text_height_px < SMALL_TEXT_PX
    if small or quality.relative_sharpness < BLURRY_RELATIVE_SHARPNESS:
        f = enlargement_for(quality)
        views += [
            ViewSpec(f"up{f:g}_sharp", upscale=f, sharpen=1.0),
            ViewSpec(f"up{f:g}_sparse", upscale=f, psm=11),
        ]
    noisy = quality.noise_sigma > NOISY_SIGMA
    if noisy:
        views.append(DENOISED)
    # Never threshold a noisy page: each noise speck becomes a black dot that the engine tries
    # to read. In E15 that view scored 0.002 word accuracy at 23 s per page on noisy JPEGs.
    if quality.contrast < LOW_CONTRAST and not noisy:
        views.append(CONTRAST_BINARY)
    if quality.illumination_range > UNEVEN_LIGHTING:
        views.append(FLATTENED)
    if ADD_OTSU_VIEWS:
        views += [OTSU, OTSU_SPARSE]
    return tuple(views)


def render_view(gray: np.ndarray, spec: ViewSpec) -> View:
    if gray.ndim != 2 or gray.dtype != np.uint8:
        raise ValueError("expected an 8-bit grayscale image")
    image = gray
    if spec.flatten:
        # Dividing by the background turns "dark ink on unevenly lit paper" into "dark ink on
        # evenly white paper". Text inside a deep shadow keeps its contrast relative to the
        # shadow, so it survives; text erased by glare does not come back.
        image = cv2.divide(image, estimate_background(image), scale=255)
    if spec.denoise:
        image = cv2.fastNlMeansDenoising(
            image, None, h=12, templateWindowSize=7, searchWindowSize=21
        )
    if spec.upscale != 1.0:
        image = cv2.resize(
            image, None, fx=spec.upscale, fy=spec.upscale, interpolation=cv2.INTER_CUBIC
        )
    if spec.sharpen > 0:
        # Unsharp mask: add back the difference between the image and a blurred copy.
        blurred = cv2.GaussianBlur(image, (0, 0), sigmaX=1.0 * spec.upscale)
        image = cv2.addWeighted(image, 1.0 + spec.sharpen, blurred, -spec.sharpen, 0)
    if spec.clahe:
        image = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(image)
    if spec.otsu:
        smoothed = cv2.GaussianBlur(image, (0, 0), sigmaX=1.0 * spec.upscale)
        _, image = cv2.threshold(smoothed, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if spec.binarize:
        block = int(31 * spec.upscale) | 1  # odd window, about two text lines tall
        image = cv2.adaptiveThreshold(
            image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 15
        )
    # Use the real output size: cv2.resize rounds, so the factor is not exactly `upscale`.
    sx = gray.shape[1] / image.shape[1]
    sy = gray.shape[0] / image.shape[0]
    return View(spec, image, Affine.scale(sx, sy))
