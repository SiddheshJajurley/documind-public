"""The engine interface every OCR adapter implements (proposal E.8)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from documind.domain.geometry import BBox


@dataclass(frozen=True, slots=True)
class OcrWord:
    text: str
    # Engine-native score rescaled to 0..1. It answers "are these pixels this string?",
    # NOT "is this field correct?", and it is not calibrated (ADR-0008).
    confidence: float
    # Pixel coordinates of the image the engine read; the canonical frame once mapped back.
    box: BBox
    line_id: int  # words the engine grouped into one text line share this id


class OcrEngineError(RuntimeError):
    """The engine failed to run (missing binary, crash, timeout). Never retried blindly."""


class OcrEngine(Protocol):
    name: str

    def version(self) -> str: ...

    def recognize_batch(
        self,
        images: Sequence[np.ndarray],
        psm: int,
        dpi: Sequence[int],
        charset: str | None = None,
    ) -> list[list[OcrWord]]:
        """Read several grayscale images with the same settings; one word list per image.
        `charset`, when given, restricts the characters the engine may output."""
        ...
