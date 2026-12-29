"""Recover printed marks that every full-page reading missed: read them one at a time.

Measured problem (experiment E15): Tesseract's full-page modes drop or misread isolated short
tokens, such as a single-digit quantity alone in a table cell, even on clean pages ("9" -> "O",
"4" -> "HP"). Voting cannot fix a word that no view read.

Algorithm:

1. **Find ink nobody read.** Split ink from paper (Otsu), then join the characters of each word
   with a horizontal dilation about 0.4 text heights wide. Keep blobs whose height is
   text-like (0.5-3 text heights). Discard blobs already covered by a consensus word.
2. **Read each blob on its own.** Crop it with a margin, enlarge it so its height is about
   40 px, and read it three ways: single-word mode, single-line mode, and single-word mode on a
   sharpened copy. A crop has no neighbours to confuse the layout analysis.
3. **Accept only agreement.** At least 2 of the 3 readings must be identical, each with
   engine confidence of at least 0.5. Agreement is support / 3, so a 2-of-3 recovery stays
   below the readability policy's 0.75 and is reviewed; 3 of 3 counts as certain.

Unrecovered blobs are counted, not discarded: printed marks that nobody could read are
evidence that something may be missing from the extraction.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from documind.domain.geometry import BBox
from documind.ocr.base import OcrEngine
from documind.ocr.consensus import ConsensusWord, Reading

CROP_TARGET_PX = 40.0
READS = (("word", 8, False), ("line", 7, False), ("word_sharp", 8, True))
# Recovery is for a few isolated misses. A page with more unread marks than this was read
# badly overall: re-reading every mark one by one is slow (in E16, recovery batches on
# distant or blurred photos ran 16-21 s each) and would not make the page trustworthy. The
# marks are reported instead, and the readability verdict routes the page to review or retake.
MAX_REGIONS = 30


@dataclass(frozen=True)
class RecoveryResult:
    recovered: list[ConsensusWord]
    unreadable: list[BBox]  # ink with no agreed reading: possible missing content


def find_unread_ink(
    gray: np.ndarray, words: Sequence[ConsensusWord], text_height_px: float
) -> list[BBox]:
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    reach = max(1, int(round(0.4 * text_height_px)))
    joined = cv2.dilate(ink, np.ones((1, reach), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    regions = []
    for i in range(1, count):
        x, y, w, h = (int(v) for v in stats[i, :4])
        if not (0.5 * text_height_px <= h <= 3 * text_height_px and w >= 0.3 * text_height_px):
            continue
        # The dilation widened the blob by `reach` on each side; undo that for the true box.
        box = BBox(x + reach / 2, y, max(x + reach / 2 + 1, x + w - reach / 2), y + h)
        covered = any(
            word.box.expanded(2).intersection_area(box) >= 0.3 * box.area for word in words
        )
        if not covered:
            regions.append(box)
    return regions


def recover_unread(
    gray: np.ndarray,
    words: Sequence[ConsensusWord],
    engine: OcrEngine,
    text_height_px: float | None,
    dpi: int,
) -> RecoveryResult:
    if text_height_px is None:
        return RecoveryResult([], [])
    regions = find_unread_ink(gray, words, text_height_px)
    if not regions:
        return RecoveryResult([], [])
    if len(regions) > MAX_REGIONS:
        return RecoveryResult([], regions)

    crops, scales = [], []
    for box in regions:
        margin = 0.6 * box.height
        y0, y1 = max(0, int(box.y0 - margin)), min(gray.shape[0], int(box.y1 + margin))
        x0, x1 = max(0, int(box.x0 - margin)), min(gray.shape[1], int(box.x1 + margin))
        scale = float(np.clip(CROP_TARGET_PX / box.height, 1.0, 6.0))
        crops.append(
            cv2.resize(gray[y0:y1, x0:x1], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        )
        scales.append(scale)

    readings: list[list[tuple[str, float, str]]] = [[] for _ in regions]
    for name, psm, sharpen in READS:
        images = [_sharpen(c) if sharpen else c for c in crops]
        batch = engine.recognize_batch(images, psm=psm, dpi=[round(dpi * s) for s in scales])
        for i, crop_words in enumerate(batch):
            confident = [w for w in crop_words if w.confidence >= 0.5]
            if confident:
                text = " ".join(w.text for w in sorted(confident, key=lambda w: w.box.x0))
                conf = sum(w.confidence for w in confident) / len(confident)
                readings[i].append((text, conf, name))

    recovered, unreadable = [], []
    for box, reads in zip(regions, readings, strict=True):
        votes = Counter(text for text, _, _ in reads)
        if not votes:
            unreadable.append(box)
            continue
        text, support = votes.most_common(1)[0]
        if support < 2:
            unreadable.append(box)
            continue
        agreeing = [(c, n) for t, c, n in reads if t == text]
        recovered.append(
            ConsensusWord(
                text=text,
                box=box,
                method="recovered",
                support=support,
                n_views=len(READS),
                agreement=round(support / len(READS), 4),
                engine_confidence=round(sum(c for c, _ in agreeing) / support, 4),
                granularity="word",
                readings=tuple(
                    Reading(t, tuple(n for tt, _, n in reads if tt == t), float(k))
                    for t, k in votes.most_common()
                ),
                seen_agreement=round(support / len(reads), 4),
            )
        )
    return RecoveryResult(recovered, unreadable)


def _sharpen(image: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(image, (0, 0), 2.0)
    return cv2.addWeighted(image, 2.0, blurred, -1.0, 0)
