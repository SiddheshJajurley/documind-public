"""Decide whether a page was read well enough, and if not, what to ask for.

Three outcomes:

- **accept**: proceed to field extraction (which still has its own checks).
- **human_review**: the image is usable, but some numbers are uncertain; a person should
  check them against the image.
- **retake_photo**: the image itself is the problem. Software cannot fix it, so the honest
  answer is to ask for a better photo instead of guessing.

Two kinds of evidence:

1. **Captured detail**: the median character height in the photo's own pixels (measured
   before any enlargement). Enlarging an image interpolates between pixels; it cannot recover
   strokes the camera never resolved. Below a minimum height, retake (Case B, too far away).
2. **How well the OCR views agreed on the numbers**: amounts, dates and quantities are what
   matter on a receipt. A number is *uncertain* when the views disagreed (low agreement), when
   it had to be rebuilt by a character vote, or when only one view saw it. Many uncertain
   numbers mean the image is too degraded (retake); a few mean a person should check them.

Whether the numbers are too badly read is learned from real receipts (ADR-0059): the mean
*seen agreement* of the page's numbers (how far the views that read each number agree; a view
that missed it abstains) below MIN_MEAN_SEEN_AGREEMENT, learned on 200 CORD train photos
(scripts/build_readability.py). The earlier rule, more than 30% of numbers below 0.75 agreement,
was set on synthetic photos; on real ones it found bad photos at AUROC 0.60 against 0.79. The
other thresholds come from experiment E16 on synthetic photos. This is a page-level check;
Phase 3 adds field-level confidence ("is the total certain?") on top of it.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from documind.ocr.consensus import ConsensusWord

_LEARNED = json.loads((Path(__file__).parents[1] / "lexicon" / "readability.json").read_text())
MIN_MEAN_SEEN_AGREEMENT = float(_LEARNED["min_mean_seen_agreement"])  # learned: 0.79

UNCERTAIN_METHODS = frozenset({"character_vote", "medoid", "best_confidence", "single_view"})


class Action(StrEnum):
    ACCEPT = "accept"
    HUMAN_REVIEW = "human_review"
    RETAKE_PHOTO = "retake_photo"


@dataclass(frozen=True, slots=True)
class ReadabilityPolicy:
    min_text_height_px: float = 8.0  # below this, too little detail was captured: retake
    review_text_height_px: float = 11.0  # below this, readable but marginal: review
    min_agreement: float = 0.75  # a number with lower view agreement is uncertain
    review_uncertain_share: float = 0.0  # any uncertain number triggers review
    # The numbers' mean seen agreement below this: the image is the problem (soft retake).
    min_mean_seen_agreement: float = MIN_MEAN_SEEN_AGREEMENT
    # Printed marks nobody could read (ocr/recovery.py). A few are normal (logos, stamps);
    # more suggest missing content. E17 saw 5 on 10 clean invoices, so 2 per page is a start.
    max_unreadable_marks: int = 2
    # Below this relative sharpness (sharpness / contrast^2, blur only) the photo is too blurry
    # to read: retake before anyone reviews garbage. Set from experiment E22; None = off.
    min_relative_sharpness: float | None = None


@dataclass(frozen=True, slots=True)
class ReadabilityReport:
    action: Action
    reasons: tuple[str, ...]
    text_height_px: float | None
    numeric_words: int
    uncertain_numeric_words: int
    uncertain_examples: tuple[str, ...]  # a few uncertain readings, for the reviewer
    # A retake for a "soft" reason only (the photo is cut off, or too many numbers are uncertain):
    # the extraction sends it to review instead when the arithmetic confirms its total, so this
    # is HUMAN_REVIEW. None for a retake the image itself causes (no text, too small, blurry).
    # ADR-0056, ADR-0058.
    fallback_action: Action | None = None


def is_uncertain(word: ConsensusWord, policy: ReadabilityPolicy) -> bool:
    return word.agreement < policy.min_agreement or word.method in UNCERTAIN_METHODS


def assess_readability(
    text_height_px: float | None,
    words: Sequence[ConsensusWord],
    policy: ReadabilityPolicy | None = None,
    document_cut_off: bool = False,
    review_flags: Sequence[str] = (),
    unreadable_marks: int = 0,
    relative_sharpness: float | None = None,
) -> ReadabilityReport:
    """`review_flags` are problems found before OCR that a person must look at whatever the
    OCR says, for example "multiple_documents" or "document_outline_not_found"."""
    policy = policy or ReadabilityPolicy()
    numeric = [w for w in words if any(ch.isdigit() for ch in w.text)]
    uncertain = [w for w in numeric if is_uncertain(w, policy)]
    examples = tuple("/".join(r.text for r in w.readings[:3]) or w.text for w in uncertain[:5])

    def report(action: Action, *reasons: str) -> ReadabilityReport:
        return ReadabilityReport(
            action, reasons, text_height_px, len(numeric), len(uncertain), examples
        )

    cut = ("document_cut_off",) if document_cut_off else ()
    if text_height_px is None or not words:
        return report(Action.RETAKE_PHOTO, *cut, "no_text_found")
    if text_height_px < policy.min_text_height_px:
        return report(Action.RETAKE_PHOTO, *cut, "insufficient_resolution")
    if (
        policy.min_relative_sharpness is not None
        and relative_sharpness is not None
        and relative_sharpness < policy.min_relative_sharpness
    ):
        return report(Action.RETAKE_PHOTO, *cut, "too_blurry")
    if not numeric:
        return report(Action.RETAKE_PHOTO, *cut, "no_numbers_found")

    share = len(uncertain) / len(numeric)
    soft = [*cut]
    if statistics.mean(w.seen_agreement for w in numeric) < policy.min_mean_seen_agreement:
        soft.append("numbers_unreadable")
    reasons = list(review_flags)
    if share > policy.review_uncertain_share and "numbers_unreadable" not in soft:
        reasons.append("uncertain_numbers")
    if text_height_px < policy.review_text_height_px:
        reasons.append("marginal_resolution")
    if unreadable_marks > policy.max_unreadable_marks:
        reasons.append("unread_marks")
    if soft:
        report_ = report(Action.RETAKE_PHOTO, *soft, *reasons)
        return replace(report_, fallback_action=Action.HUMAN_REVIEW)
    return report(Action.HUMAN_REVIEW if reasons else Action.ACCEPT, *reasons)
