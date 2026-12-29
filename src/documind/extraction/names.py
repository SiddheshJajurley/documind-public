"""Item and supplier names: when the OCR's word is not a word, choose what it most likely was
(docs/WORD_UNDERSTANDING_DESIGN.md, fix 3b).

The noisy-channel rule: the best word w maximises P(what the OCR saw | w) x P(w).
- P(w), the vocabulary: item-name words of CORD's train split and common English words (SCOWL),
  learned by scripts/build_names.py, plus unit suffixes seen after numbers ("600ml").
- P(seen | w), the confusion model: how often the OCR keeps, swaps, drops or adds each character,
  counted on synthetic documents with known text by the same script.

A word is changed only when all of these hold:
1. it was read by OCR (a PDF text layer is exact) and the reading is not in the vocabulary;
2. the replacement is one the engines produced, or one character change away;
3. the replacement is in the vocabulary, and beats every other candidate by MARGIN (log units),
   a threshold the builder fits on dev data so that no right word becomes wrong.
Only item and supplier names are read here: amounts, dates and numbers keep their own parsers.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from documind.extraction.tokens import Token
from documind.text.align import align

LEXICON = Path(__file__).parents[1] / "lexicon"
NOTE = "name_corrected"
# Pseudo-counts for a SCOWL word by level (10 = most common English words), on the same scale as
# a word's count in CORD train item names: a rough frequency, used only to rank candidates.
SCOWL_WEIGHT = {"10": 20.0, "20": 10.0, "35": 3.0, "40": 2.0, "50": 1.0}
SMOOTHING = 0.5
SYMBOLS = 40  # letters, digits and common marks: the alphabet the smoothing spreads over
EDGE = ".,:;()\"'"  # punctuation kept as it is around a word ("!" is not: it may be an "l")
ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
UNIT_WORD = re.compile(r"(\d+)(\D{1,3})")
MIN_LETTERS = 3


@dataclass(frozen=True)
class NameModel:
    prior: dict[str, float]  # log P(word)
    units: frozenset[str]
    edits: Counter  # "t>o" counts; "t>" dropped, ">o" inserted
    seen: Counter  # how often each true character was seen
    margin: float  # the lead a correction needs, fitted by scripts/build_names.py on dev data
    typical: float  # median log P(word)
    unknown: float  # log P(a name word is not in the vocabulary)
    letters: dict[str, float]  # log P(letter) in name words, "$" = the word's end

    def unknown_word(self, word: str) -> float:
        """log P(word) for a word outside the vocabulary: there are endlessly many such
        strings, so each one is far less likely than a known word."""
        floor = min(self.letters.values())
        return self.unknown + sum(self.letters.get(c, floor) for c in word + "$")

    def channel(self, truth: str, seen: str) -> float:
        """log P(seen | truth) over a letter-by-letter alignment."""
        total = 0.0
        for t, o in align(truth, seen):
            key = f"{t or ''}>{o or ''}"
            base = self.seen[t] if t else sum(self.seen.values())
            total += math.log((self.edits[key] + SMOOTHING) / (base + SMOOTHING * SYMBOLS))
        return total


@cache
def model() -> NameModel | None:
    try:
        vocabulary = json.loads((LEXICON / "vocabulary.json").read_text(encoding="utf-8"))
        confusion = json.loads((LEXICON / "confusion.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    counts: Counter = Counter(vocabulary["cord_counts"])
    for level, words in vocabulary["scowl_level"].items():
        for word in words.split():
            counts[word] += SCOWL_WEIGHT[level]
    total = sum(counts.values())
    edits = Counter(confusion["counts"])
    seen: Counter = Counter()
    for key, n in edits.items():
        t, _ = key.split(">", 1)
        if t:
            seen[t] += n
    prior = {w: math.log(n / total) for w, n in counts.items()}
    ordered = sorted(prior.values())
    letter_total = sum(vocabulary["letter_counts"].values())
    return NameModel(
        prior,
        frozenset(vocabulary["unit_suffixes"]),
        edits,
        seen,
        confusion.get("margin") if confusion.get("margin") is not None else math.inf,
        ordered[len(ordered) // 2],
        math.log(vocabulary["unknown_rate"]),
        {c: math.log(n / letter_total) for c, n in vocabulary["letter_counts"].items()},
    )


def _one_edit(word: str) -> set[str]:
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    return (
        {a + b[1:] for a, b in splits if b}
        | {a + c + b[1:] for a, b in splits if b for c in ALPHABET}
        | {a + c + b for a, b in splits for c in ALPHABET}
    )


def _known(m: NameModel, word: str) -> bool:
    """Left as read: a vocabulary word, or a number with letters ("1L", "6x"): a unit the
    vocabulary does not know is not judged."""
    unit = UNIT_WORD.fullmatch(word)
    return word in m.prior or (unit is not None and unit[2].isalpha())


def _target(m: NameModel, word: str) -> bool:
    """Allowed as a replacement: a vocabulary word, or a number with a learned unit."""
    unit = UNIT_WORD.fullmatch(word)
    return word in m.prior or (unit is not None and unit[2] in m.units)


def _log_prior(m: NameModel, word: str) -> float:
    unit = UNIT_WORD.fullmatch(word)
    if unit is not None and unit[2] in m.units:
        return m.typical  # a number with a known unit: as likely as a typical word
    return m.prior[word]


def _case_like(word: str, model_text: str) -> str:
    if model_text.isupper():
        return word.upper()
    if model_text[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def ranked(text: str, readings: Sequence[str] = ()) -> tuple[float, str] | None:
    """The best word for an unknown OCR word and its lead in log units over both the next best
    word and keeping the word as read (`NameModel.unknown_word`). None when the word is known,
    too short, or nothing in reach is a word."""
    m = model()
    core = text.strip(EDGE)
    lower = core.lower()
    unit_shaped = UNIT_WORD.fullmatch(lower) is not None and any(c.isalpha() for c in lower)
    if m is None or not (unit_shaped or sum(c.isalpha() for c in lower) >= MIN_LETTERS):
        return None  # 2-letter words ("oi") have too many neighbours
    if _known(m, lower) or not lower.isascii():
        return None
    seen = {lower} | {r.strip(EDGE).lower() for r in readings if r.strip(EDGE)}
    candidates = {c for c in _one_edit(lower) if _target(m, c)} | {r for r in seen if _target(m, r)}
    if not candidates:
        return None
    # Each candidate against the closest reading the engines produced: a view that read "Dish"
    # is evidence for "Dish" even when the vote settled on "Ddeoh".
    scored = sorted(
        ((max(m.channel(c, r) for r in seen) + _log_prior(m, c), c) for c in candidates),
        reverse=True,
    )
    keep = m.channel(lower, lower) + m.unknown_word(lower)
    runner_up = max(keep, scored[1][0]) if len(scored) > 1 else keep
    return scored[0][0] - runner_up, scored[0][1]


def best_word(text: str, readings: Sequence[str] = ()) -> str | None:
    """The word `text` most likely was, or None when it stays as read."""
    m = model()
    best = ranked(text, readings)
    if m is None or best is None or best[0] < m.margin:
        return None  # nothing clearly better: the reviewer sees it as read
    core = text.strip(EDGE)
    start = text.index(core)
    return text[:start] + _case_like(best[1], core) + text[start + len(core) :]


def correct_words(tokens: Sequence[Token]) -> tuple[str, bool]:
    """A name's text from its words, each OCR word possibly corrected."""
    words, changed = [], False
    for t in tokens:
        better = None if t.method == "text_layer" else best_word(t.text, t.readings)
        words.append(better or t.text)
        changed |= better is not None
    return " ".join(words), changed
