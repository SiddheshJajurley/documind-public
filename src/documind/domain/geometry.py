"""Boxes and affine transforms.

Convention (ADR-0003): origin at the top-left corner, x grows to the right, y grows downwards.
Coordinates are pixel *edges*, not pixel centres: a box from x0=10 to x1=20 covers pixels 10..19.
With that convention, resizing an image by a factor s maps every coordinate by exactly s.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

Points = np.ndarray  # shape (N, 2), float


@dataclass(frozen=True, slots=True)
class BBox:
    """An axis-aligned box: x0 <= x1 and y0 <= y1."""

    x0: float
    y0: float
    x1: float
    y1: float

    def __post_init__(self) -> None:
        if not (self.x0 <= self.x1 and self.y0 <= self.y1):
            raise ValueError(f"invalid box: {self}")

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> tuple[float, float]:
        return (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2

    def corners(self) -> Points:
        """The four corners, clockwise from the top-left."""
        return np.array(
            [[self.x0, self.y0], [self.x1, self.y0], [self.x1, self.y1], [self.x0, self.y1]],
            dtype=float,
        )

    def intersection_area(self, other: BBox) -> float:
        return _overlap(self.x0, self.x1, other.x0, other.x1) * _overlap(
            self.y0, self.y1, other.y0, other.y1
        )

    def iou(self, other: BBox) -> float:
        """Intersection over union: 1 for identical boxes, 0 for disjoint ones."""
        inter = self.intersection_area(other)
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0

    def horizontal_overlap(self, other: BBox) -> float:
        """Shared width divided by the narrower box's width (1 when one spans the other)."""
        narrower = min(self.width, other.width)
        return _overlap(self.x0, self.x1, other.x0, other.x1) / narrower if narrower > 0 else 0.0

    def vertical_overlap(self, other: BBox) -> float:
        """Shared height divided by the shorter box's height. Near 1 means 'same text line'."""
        shorter = min(self.height, other.height)
        return _overlap(self.y0, self.y1, other.y0, other.y1) / shorter if shorter > 0 else 0.0

    def union(self, other: BBox) -> BBox:
        return BBox(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )

    def contains_point(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def expanded(self, margin: float) -> BBox:
        return BBox(self.x0 - margin, self.y0 - margin, self.x1 + margin, self.y1 + margin)

    def scaled(self, sx: float, sy: float) -> BBox:
        return BBox(self.x0 * sx, self.y0 * sy, self.x1 * sx, self.y1 * sy)

    def normalized(self, page_width: float, page_height: float) -> BBox:
        """The IR stores boxes as fractions of the page, so they survive any render DPI."""
        return self.scaled(1 / page_width, 1 / page_height)

    @staticmethod
    def from_points(points: Points) -> BBox:
        """The smallest axis-aligned box containing every point."""
        xs, ys = points[:, 0], points[:, 1]
        return BBox(float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))

    @staticmethod
    def union_all(boxes: list[BBox]) -> BBox:
        if not boxes:
            raise ValueError("union_all needs at least one box")
        return BBox(
            min(b.x0 for b in boxes),
            min(b.y0 for b in boxes),
            max(b.x1 for b in boxes),
            max(b.y1 for b in boxes),
        )


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


@dataclass(frozen=True, slots=True)
class Affine:
    """A 2-D affine transform stored as a 3x3 matrix acting on column vectors [x, y, 1].

    `a @ b` means "apply b, then a", the same order as matrix multiplication.
    """

    matrix: np.ndarray

    @staticmethod
    def identity() -> Affine:
        return Affine(np.eye(3))

    @staticmethod
    def scale(sx: float, sy: float | None = None) -> Affine:
        return Affine(np.diag([sx, sx if sy is None else sy, 1.0]))

    @staticmethod
    def translation(tx: float, ty: float) -> Affine:
        return Affine(np.array([[1.0, 0.0, tx], [0.0, 1.0, ty], [0.0, 0.0, 1.0]]))

    @staticmethod
    def rotation(degrees: float) -> Affine:
        """Rotation about the origin. With y pointing down, positive angles turn clockwise."""
        t = math.radians(degrees)
        c, s = math.cos(t), math.sin(t)
        return Affine(np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]))

    def __matmul__(self, other: Affine | Homography) -> Affine | Homography:
        if isinstance(other, Homography):
            return Homography(self.matrix @ other.matrix)
        return Affine(self.matrix @ other.matrix)

    def inverse(self) -> Affine:
        return Affine(np.linalg.inv(self.matrix))

    def apply(self, points: Points) -> Points:
        pts = np.asarray(points, dtype=float)
        return (np.c_[pts, np.ones(len(pts))] @ self.matrix.T)[:, :2]

    def map_box(self, box: BBox) -> tuple[Points, BBox]:
        """Map a box's corners. Returns the exact quadrilateral and its bounding box.

        Under rotation the bounding box is larger than the quadrilateral: that is why the
        IR keeps the polygon too (measured in docs/ENVIRONMENT.md, experiment E00).
        """
        quad = self.apply(box.corners())
        return quad, BBox.from_points(quad)


@dataclass(frozen=True, slots=True)
class Homography:
    """A projective transform: what a camera does to a flat page seen at an angle.

    Unlike an affine transform it does not keep parallel lines parallel: the far edge of a
    receipt photographed at a slant comes out shorter than the near edge. A point (x, y) maps
    to (u/w, v/w) where [u, v, w] = matrix @ [x, y, 1]; the division by w is the perspective.
    """

    matrix: np.ndarray

    @staticmethod
    def from_points(src: Points, dst: Points) -> Homography:
        """The homography that sends 4 source points to 4 destination points.

        Direct linear transform: each pair (x, y) -> (u, v) gives two linear equations in the
        8 unknown matrix entries (the 9th is fixed to 1), so 4 pairs give a solvable 8x8 system.
        It fails (singular matrix) when 3 of the points are on one line.
        """
        src, dst = np.asarray(src, dtype=float), np.asarray(dst, dtype=float)
        if src.shape != (4, 2) or dst.shape != (4, 2):
            raise ValueError("need exactly 4 source and 4 destination points")
        rows, rhs = [], []
        for (x, y), (u, v) in zip(src, dst, strict=True):
            rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
            rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
            rhs += [u, v]
        h = np.linalg.solve(np.array(rows), np.array(rhs))
        return Homography(np.append(h, 1.0).reshape(3, 3))

    def __matmul__(self, other: Affine | Homography) -> Homography:
        return Homography(self.matrix @ other.matrix)

    def inverse(self) -> Homography:
        return Homography(np.linalg.inv(self.matrix))

    def apply(self, points: Points) -> Points:
        pts = np.asarray(points, dtype=float)
        projected = np.c_[pts, np.ones(len(pts))] @ self.matrix.T
        return projected[:, :2] / projected[:, 2:3]

    def map_box(self, box: BBox) -> tuple[Points, BBox]:
        quad = self.apply(box.corners())
        return quad, BBox.from_points(quad)
