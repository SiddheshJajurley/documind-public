import math

import numpy as np
import pytest

from documind.domain.geometry import Affine, BBox


def test_iou_of_identical_disjoint_and_half_overlapping_boxes() -> None:
    a = BBox(0, 0, 10, 10)
    assert a.iou(a) == 1.0
    assert a.iou(BBox(20, 20, 30, 30)) == 0.0
    # Shifted by half its width: intersection 50, union 150.
    assert a.iou(BBox(5, 0, 15, 10)) == pytest.approx(1 / 3)


def test_overlap_ratios_use_the_smaller_box() -> None:
    wide, narrow = BBox(0, 0, 100, 10), BBox(40, 2, 50, 8)
    assert wide.horizontal_overlap(narrow) == 1.0  # the narrow box is fully under the wide one
    assert wide.vertical_overlap(narrow) == 1.0
    assert wide.vertical_overlap(BBox(0, 10, 100, 20)) == 0.0  # touching lines do not overlap


def test_invalid_box_is_rejected() -> None:
    with pytest.raises(ValueError):
        BBox(10, 0, 5, 10)


def test_scaling_maps_edges_exactly() -> None:
    _, mapped = Affine.scale(0.5).map_box(BBox(10, 20, 30, 40))
    assert mapped == BBox(5, 10, 15, 20)


def test_round_trip_through_rotation_skew_and_scale_is_exact() -> None:
    """Experiment E00(a) as a unit test: forward then inverse returns the original box."""
    transform = Affine.translation(1200, 50) @ Affine.rotation(93.0) @ Affine.scale(0.9)
    rng = np.random.default_rng(0)
    for _ in range(100):
        x0, y0 = rng.uniform(0, 1500, 2)
        box = BBox(x0, y0, x0 + rng.uniform(5, 300), y0 + rng.uniform(5, 40))
        quad, _ = transform.map_box(box)
        back = BBox.from_points(transform.inverse().apply(quad))
        assert back.iou(box) == pytest.approx(1.0, abs=1e-9)


def test_bounding_box_of_a_rotated_box_is_larger_than_the_box() -> None:
    """Why the IR keeps polygons: under 3 degrees of skew a wide word's bounding box grows."""
    word = BBox(0, 0, 300, 30)
    _, bbox_after = Affine.rotation(3.0).map_box(word)
    assert bbox_after.area > word.area * 1.4
    assert math.isclose(Affine.rotation(3.0).inverse().matrix[0, 1], math.sin(math.radians(3)))
