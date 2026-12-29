"""Read one page through several views and fuse the results.

    quality = measure_quality(page)      what is wrong with the image?
    views   = plan_views(quality)        which fixes are worth an OCR pass?
    per_view = read_views(...)           OCR every view (in bands if it is huge),
                                         boxes mapped back to the page frame
    consensus = build_consensus(...)     cluster and vote, word by word

`read_views` and `build_consensus` are separate so experiments can OCR every view once and
then compare any subset of views without paying for OCR again.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from documind.domain.geometry import Affine
from documind.imaging.quality import ImageQuality, measure_quality
from documind.imaging.views import ViewSpec, plan_views, render_view
from documind.ocr.base import OcrEngine, OcrWord
from documind.ocr.consensus import (
    ConsensusConfig,
    ConsensusResult,
    ConsensusWord,
    ViewReading,
    build_consensus,
)
from documind.ocr.recovery import RecoveryResult, recover_unread
from documind.ocr.tiling import Band, merge_bands, plan_bands

# Largest image handed to the engine in one piece. An enlarged long receipt above this is
# read in overlapping bands (ocr/tiling.py). 12 MP is about a 3000 x 4000 image.
MAX_VIEW_PIXELS = 12_000_000


@dataclass(frozen=True)
class PageReading:
    quality: ImageQuality
    views: tuple[ViewSpec, ...]
    per_view: dict[str, list[OcrWord]]  # boxes in the input image's pixel frame
    consensus: ConsensusResult
    ocr_seconds: float
    bands_per_view: dict[str, int]  # 1 = read whole; more = read in overlapping bands
    recovery: RecoveryResult = RecoveryResult([], [])

    @property
    def words(self) -> list[ConsensusWord]:
        """Consensus words plus recovered ones, top to bottom, left to right."""
        return sorted(
            [*self.consensus.words, *self.recovery.recovered],
            key=lambda w: (round(w.box.center[1] / max(w.box.height, 1.0)), w.box.x0),
        )


def read_views(
    gray: np.ndarray,
    engine: OcrEngine,
    specs: Sequence[ViewSpec],
    dpi: int,
    text_height_px: float | None = None,
    max_view_pixels: int = MAX_VIEW_PIXELS,
) -> tuple[dict[str, list[OcrWord]], dict[str, int]]:
    """OCR every view, batching all images that share a page segmentation mode into one call."""
    height, width = gray.shape
    jobs: list[tuple[int, Band, np.ndarray, Affine]] = []  # (spec index, band, image, to page)
    for i, spec in enumerate(specs):
        for band in plan_bands(height, width, spec.upscale, max_view_pixels, text_height_px):
            view = render_view(gray[band.y0 : band.y1], spec)
            jobs.append((i, band, view.image, Affine.translation(0, band.y0) @ view.to_canonical))

    by_psm: dict[int, list[int]] = defaultdict(list)
    for j, (i, *_rest) in enumerate(jobs):
        by_psm[specs[i].psm].append(j)
    words_of_job: dict[int, list[OcrWord]] = {}
    for psm, job_ids in by_psm.items():
        batch = engine.recognize_batch(
            [jobs[j][2] for j in job_ids],
            psm=psm,
            dpi=[round(dpi * specs[jobs[j][0]].upscale) for j in job_ids],
        )
        for j, words in zip(job_ids, batch, strict=True):
            to_page = jobs[j][3]
            words_of_job[j] = [
                OcrWord(w.text, w.confidence, to_page.map_box(w.box)[1], w.line_id) for w in words
            ]

    result: dict[str, list[OcrWord]] = {}
    bands: dict[str, int] = {}
    for i, spec in enumerate(specs):
        reads = [(band, words_of_job[j]) for j, (k, band, *_r) in enumerate(jobs) if k == i]
        bands[spec.name] = len(reads)
        result[spec.name] = (
            reads[0][1] if len(reads) == 1 else merge_bands(reads, height, text_height_px)
        )
    return result, bands


def read_page(
    gray: np.ndarray,
    engine: OcrEngine,
    dpi: int,
    views: Sequence[ViewSpec] | None = None,
    config: ConsensusConfig | None = None,
    max_view_pixels: int = MAX_VIEW_PIXELS,
    recover: bool = True,
    voters: Sequence[OcrEngine] = (),
    voter_weight: float = 1.0,
) -> PageReading:
    """`voters`: other OCR engines that each read the page once and vote in the consensus like
    one more view (docs/SECOND_OCR_ENGINE_DESIGN.md). A different engine makes different
    mistakes, which more views of one engine cannot outvote."""
    quality = measure_quality(gray)
    specs = tuple(views) if views is not None else plan_views(quality)
    start = time.perf_counter()
    per_view, bands = read_views(gray, engine, specs, dpi, quality.text_height_px, max_view_pixels)
    readings = [ViewReading(s.name, tuple(per_view[s.name]), s.weight) for s in specs]
    for voter in voters:
        words = voter.recognize_batch([gray], psm=3, dpi=[dpi])[0]
        per_view[voter.name] = words
        readings.append(ViewReading(voter.name, tuple(words), voter_weight, voter=True))
    consensus = build_consensus(readings, config)
    recovery = (
        recover_unread(gray, consensus.words, engine, quality.text_height_px, dpi)
        if recover
        else RecoveryResult([], [])
    )
    seconds = time.perf_counter() - start
    return PageReading(quality, specs, per_view, consensus, seconds, bands, recovery)
