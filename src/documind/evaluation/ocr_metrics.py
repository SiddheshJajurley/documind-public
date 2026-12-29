"""Word-level OCR metrics against ground truth with boxes.

Matching is by position, not by text, so a misread word counts as an error rather than
silently disappearing: each predicted word is assigned to the ground-truth word it overlaps
most (its centre must fall inside that word's box, widened by 30% of the word's height).
A truth word's prediction is all words assigned to it, joined left to right.

- word accuracy:    truth words read exactly
- numeric accuracy: the same, only over truth words that contain a digit (amounts, dates, IDs)
- CER:              character edits / truth characters, pooled over the page (section I.2)
- false positives:  predicted words that match no truth word (speckle, hallucinated text)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from documind.domain.geometry import BBox
from documind.text.align import levenshtein


@dataclass(frozen=True, slots=True)
class LabeledBox:
    text: str
    box: BBox


@dataclass(frozen=True, slots=True)
class WordScore:
    words: int = 0
    correct: int = 0
    numeric_words: int = 0
    numeric_correct: int = 0
    char_errors: int = 0
    chars: int = 0
    false_positives: int = 0

    def __add__(self, other: WordScore) -> WordScore:
        return WordScore(*(a + b for a, b in zip(self._values(), other._values(), strict=True)))

    def _values(self) -> tuple[int, ...]:
        return (
            self.words,
            self.correct,
            self.numeric_words,
            self.numeric_correct,
            self.char_errors,
            self.chars,
            self.false_positives,
        )

    @property
    def word_accuracy(self) -> float:
        return self.correct / self.words if self.words else 0.0

    @property
    def numeric_accuracy(self) -> float:
        return self.numeric_correct / self.numeric_words if self.numeric_words else 0.0

    @property
    def cer(self) -> float:
        return self.char_errors / self.chars if self.chars else 0.0


def score_words(truth: Sequence[LabeledBox], predicted: Sequence[LabeledBox]) -> WordScore:
    assigned: list[list[LabeledBox]] = [[] for _ in truth]
    false_positives = 0
    for p in predicted:
        cx, cy = p.box.center
        best, best_iou = None, -1.0
        for i, t in enumerate(truth):
            if t.box.expanded(0.3 * t.box.height).contains_point(cx, cy):
                iou = t.box.iou(p.box)
                if iou > best_iou:
                    best, best_iou = i, iou
        if best is None:
            false_positives += 1
        else:
            assigned[best].append(p)

    correct = numeric = numeric_correct = char_errors = chars = 0
    for t, preds in zip(truth, assigned, strict=True):
        hypothesis = " ".join(p.text for p in sorted(preds, key=lambda p: p.box.x0))
        is_correct = hypothesis == t.text
        correct += is_correct
        if any(ch.isdigit() for ch in t.text):
            numeric += 1
            numeric_correct += is_correct
        char_errors += levenshtein(hypothesis, t.text)
        chars += len(t.text)
    return WordScore(
        len(truth), correct, numeric, numeric_correct, char_errors, chars, false_positives
    )


def values_read_exactly(values: Sequence[str], predicted: Sequence[LabeledBox]) -> dict[str, bool]:
    """Were key values (invoice number, dates, totals) read as one exact word anywhere?"""
    texts = {p.text for p in predicted}
    return {v: v in texts for v in values}
