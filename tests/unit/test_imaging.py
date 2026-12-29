import numpy as np

from documind.domain.geometry import BBox
from documind.imaging.quality import ImageQuality, measure_quality
from documind.imaging.views import (
    BASE,
    CONTRAST_BINARY,
    DENOISED,
    SPARSE,
    UPSCALED_SHARP,
    UPSCALED_SPARSE,
    ViewSpec,
    plan_views,
    render_view,
)
from documind.synth.degrade import Degradation, degrade


def test_blur_lowers_sharpness(invoice_page) -> None:
    gray, _ = invoice_page
    sharp = measure_quality(gray).sharpness
    blurred = measure_quality(degrade(gray, Degradation("blur", blur_sigma=2.0))).sharpness
    assert blurred < sharp / 2


def test_added_noise_is_detected(invoice_page) -> None:
    gray, _ = invoice_page
    clean = measure_quality(gray).noise_sigma
    noisy = measure_quality(degrade(gray, Degradation("noise", noise_sigma=15.0))).noise_sigma
    assert noisy > clean + 5


def test_text_height_halves_when_resolution_halves(invoice_page) -> None:
    gray, _ = invoice_page
    full = measure_quality(gray).text_height_px
    half = measure_quality(degrade(gray, Degradation("lowres", scale=0.5))).text_height_px
    assert full is not None and half is not None
    assert 0.35 < half / full < 0.65


def test_blank_page_has_no_text_height() -> None:
    assert measure_quality(np.full((200, 200), 255, dtype=np.uint8)).text_height_px is None


def test_upscaled_view_maps_back_to_the_page_frame(invoice_page) -> None:
    gray, _ = invoice_page
    view = render_view(gray, ViewSpec("up2", upscale=2.0))
    h, w = view.image.shape
    assert (abs(h - 2 * gray.shape[0]) <= 1) and (abs(w - 2 * gray.shape[1]) <= 1)
    _, whole = view.to_canonical.map_box(BBox(0, 0, w, h))
    assert whole == BBox(0, 0, gray.shape[1], gray.shape[0])


def test_binarized_view_is_pure_black_and_white(invoice_page) -> None:
    gray, _ = invoice_page
    values = np.unique(render_view(gray, CONTRAST_BINARY).image)
    assert set(values.tolist()) <= {0, 255}


def _quality(**overrides) -> ImageQuality:
    fields = dict(
        width=1600,
        height=2300,
        sharpness=400.0,  # relative sharpness 400 / 200^2 = 0.01: sharp
        noise_sigma=0.2,
        contrast=200.0,
        text_height_px=25.0,
    )
    return ImageQuality(**(fields | overrides))


def test_clean_page_needs_only_two_passes() -> None:
    assert plan_views(_quality()) == (BASE, SPARSE)


def test_blurry_text_adds_2x_views() -> None:
    # relative sharpness 10 / 200^2 = 0.00025: blurry
    assert plan_views(_quality(sharpness=10.0)) == (BASE, SPARSE, UPSCALED_SHARP, UPSCALED_SPARSE)


def test_faded_but_sharp_text_is_not_mistaken_for_blur() -> None:
    # Fading to half contrast quarters raw sharpness; the relative measure is unchanged.
    views = plan_views(_quality(sharpness=100.0, contrast=100.0))
    assert UPSCALED_SHARP not in views and CONTRAST_BINARY in views


def test_noisy_pages_are_never_binarized() -> None:
    views = plan_views(_quality(noise_sigma=2.0, contrast=100.0))
    assert DENOISED in views and CONTRAST_BINARY not in views


def test_small_text_is_enlarged_towards_the_target_height_but_at_most_4x() -> None:
    small = plan_views(_quality(text_height_px=10.0))  # 28 / 10 = 2.8 -> 3.0
    assert [v.upscale for v in small[2:]] == [3.0, 3.0]
    tiny = plan_views(_quality(text_height_px=5.0))  # 28 / 5 = 5.6 -> capped
    assert [v.upscale for v in tiny[2:]] == [4.0, 4.0]


def test_faded_print_has_lower_ink_contrast(invoice_page) -> None:
    gray, _ = invoice_page
    faded = (255 - (255 - gray.astype(float)) * 0.4).astype(np.uint8)
    assert measure_quality(faded).contrast < 0.6 * measure_quality(gray).contrast


def test_shadows_raise_illumination_range_and_the_flatten_view_removes_it(invoice_page) -> None:
    from documind.imaging.views import FLATTENED

    gray, _ = invoice_page
    ramp = np.linspace(1.0, 0.45, gray.shape[1])[None, :]
    shadowed = (gray.astype(float) * ramp).astype(np.uint8)
    assert measure_quality(shadowed).illumination_range > 60
    flat = render_view(shadowed, FLATTENED).image
    assert measure_quality(flat).illumination_range < 20


def test_noise_and_low_contrast_add_their_views() -> None:
    assert DENOISED in plan_views(_quality(noise_sigma=2.0))
    assert CONTRAST_BINARY in plan_views(_quality(contrast=90.0, sharpness=81.0))
