"""Multi-view OCR consensus: cluster words that several views read at the same place, then vote.

Why it works: the views make *different* mistakes. Blur may turn 8 into 3 in the original view
while the sharpened view reads it right; a tiny "2" may be dropped by automatic layout analysis
but found by sparse-text mode. If the errors are not all the same, the majority is right more
often than any single view. (This is the idea behind ROVER, Fiscus 1997, for speech recognition.)

The algorithm, per page:

1. **Cluster.** Two words from *different* views are linked if they sit on the same line
   (vertical overlap >= 0.5 of the shorter box) and cover the same stretch of it (horizontal
   overlap >= 0.5 of the narrower box). Linked words form groups (connected components, found
   with union-find). A group is one region of the page, as seen by every view that saw it.
   Words from the same view are never linked directly, but can share a group when another view
   merged them: "Invoice" + "No:" in one view and "InvoiceNo:" in another.
2. **Read per view.** Inside a group, each view's reading is its words joined left to right.
   Views with no words there abstain.
3. **Vote.** Score each distinct reading by the sum of weight x engine confidence of the views
   that produced it, with a small bonus for numeric readings that form a valid amount or date.
   - every view that saw the region agrees            -> "unanimous"
   - one reading has more supporting views than any other -> "majority"
   - three or more readings, all different            -> character-level vote: "character_vote"
     when it builds a new text, "medoid" when it settles on one of the readings
   - otherwise                                         -> the highest score ("best_confidence")
   A reading seen by a single view is kept only if its engine confidence is high enough,
   which removes speckle "words" that one binarized view hallucinated.
4. **Character vote.** Pick the reading closest to all others (the weighted medoid) as a pivot,
   align every reading to it, and vote per character position. From "1,476.0O", "l,476.00"
   and "1.476.00" it rebuilds "1,476.00", which no single view produced.

Every output word keeps the readings it was chosen from, its support and its agreement, so the
evidence and review layers can see how contested it was. Agreement is a signal for the field
confidence model (ADR-0008); it is not itself a calibrated probability.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from documind.domain.geometry import BBox
from documind.ocr.base import OcrWord
from documind.text.align import align, normalized_edit_distance


@dataclass(frozen=True, slots=True)
class ViewReading:
    """One view's OCR output, with boxes already mapped into the canonical frame."""

    view: str
    words: tuple[OcrWord, ...]
    weight: float = 1.0
    voter: bool = False  # another OCR engine (RapidOCR), not a view of the main one


@dataclass(frozen=True, slots=True)
class Reading:
    """One distinct text reading of a region and the views that produced it."""

    text: str
    views: tuple[str, ...]
    score: float


@dataclass(frozen=True, slots=True)
class ConsensusWord:
    text: str
    box: BBox
    method: str  # unanimous | majority | character_vote | medoid | best_confidence | single_view
    support: int  # views whose reading of the region is exactly the chosen text
    n_views: int  # views that were run on the page
    agreement: float  # 0..1: weighted similarity of every view's reading to the chosen text
    engine_confidence: float  # mean engine confidence of the supporting words
    granularity: str  # "word": box from engine words; "estimated": split from a region's box
    readings: tuple[Reading, ...]  # every distinct reading of the region, best first
    # Like `agreement`, but over the views that read something here: a view that missed the
    # word abstains instead of counting as a disagreement. On real photos small text is missed
    # by some views, and this, not `agreement`, tells a misread number apart (ADR-0059: CORD
    # train, AUROC 0.70 against 0.63 per number, 0.79 against 0.60 per photo).
    seen_agreement: float = 1.0
    # The other engine's say (ADR-0062): "agree" (its reading is the chosen text), "disagree",
    # "missed" (it read nothing here), or "" (no other engine on the page). The engines fail
    # differently, so their agreement is evidence.
    engine: str = ""


@dataclass(frozen=True, slots=True)
class ConsensusConfig:
    min_vertical_overlap: float = 0.5
    min_horizontal_overlap: float = 0.5
    single_view_min_confidence: float = 0.6
    # Off by default: in E15 it produced 0 correct words out of 55 across six damage types.
    # Real OCR disagreements differ in word splitting and garbage characters, not in
    # independent single-character slips, so per-character merging builds nonsense.
    # Kept as an experimental option with its tests; never trusted without review.
    character_vote: bool = False
    plausibility_bonus: float = 0.25


@dataclass(frozen=True)
class ConsensusResult:
    words: list[ConsensusWord]
    dropped: list[Reading] = field(default_factory=list)  # low-confidence single-view readings


_PLAUSIBLE_NUMBER = [
    re.compile(r"[-+]?\d{1,3}(,\d{3})*(\.\d{1,2})?"),  # 1,476.00 or 476
    re.compile(r"[-+]?\d{1,3}(\.\d{3})*(,\d{1,2})?"),  # 1.476,00 (European)
    re.compile(r"[-+]?\d+([.,]\d{1,2})?"),  # 1476.00
    re.compile(r"\d{1,2}[./-]\d{1,2}[./-](\d{2}|\d{4})"),  # 03/04/2026
    re.compile(r"\d{1,3}([.,]\d+)?%"),  # 23%
]


def is_plausible_number(text: str) -> bool:
    return any(p.fullmatch(text) for p in _PLAUSIBLE_NUMBER)


def build_consensus(
    views: Sequence[ViewReading],
    config: ConsensusConfig | None = None,
    plausible: Callable[[str], bool] = is_plausible_number,
) -> ConsensusResult:
    config = config or ConsensusConfig()
    nodes = [(v, word) for v, reading in enumerate(views) for word in reading.words]
    if not nodes:
        return ConsensusResult([])
    total_weight = sum(r.weight for r in views)
    groups = _cluster(nodes, config)

    words: list[ConsensusWord] = []
    dropped: list[Reading] = []
    for group in _reading_order([[nodes[i] for i in g] for g in groups]):
        result = _decide(group, views, total_weight, config, plausible)
        if isinstance(result, Reading):
            dropped.append(result)
        else:
            words.extend(result)
    return ConsensusResult(words, dropped)


def _cluster(nodes: list[tuple[int, OcrWord]], config: ConsensusConfig) -> list[list[int]]:
    """Union-find over 'same place, different view' links. Pairwise overlaps are computed in
    row blocks with NumPy, so memory stays small even with thousands of words."""
    boxes = np.array([[w.box.x0, w.box.y0, w.box.x1, w.box.y1] for _, w in nodes])
    view_ids = np.array([v for v, _ in nodes])
    widths = np.maximum(boxes[:, 2] - boxes[:, 0], 1e-9)
    heights = np.maximum(boxes[:, 3] - boxes[:, 1], 1e-9)
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    block = 256
    for start in range(0, len(nodes), block):
        rows = slice(start, min(start + block, len(nodes)))
        b = boxes[rows]
        ix = np.minimum(b[:, None, 2], boxes[None, :, 2]) - np.maximum(
            b[:, None, 0], boxes[None, :, 0]
        )
        iy = np.minimum(b[:, None, 3], boxes[None, :, 3]) - np.maximum(
            b[:, None, 1], boxes[None, :, 1]
        )
        h_overlap = np.clip(ix, 0, None) / np.minimum(widths[rows, None], widths[None, :])
        v_overlap = np.clip(iy, 0, None) / np.minimum(heights[rows, None], heights[None, :])
        linked = (
            (h_overlap >= config.min_horizontal_overlap)
            & (v_overlap >= config.min_vertical_overlap)
            & (view_ids[rows, None] != view_ids[None, :])
        )
        for r, c in zip(*np.nonzero(linked), strict=True):
            a, b_ = find(int(r) + start), find(int(c))
            if a != b_:
                parent[a] = b_

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(nodes)):
        groups[find(i)].append(i)
    return list(groups.values())


def _reading_order(groups: list[list[tuple[int, OcrWord]]]) -> list[list[tuple[int, OcrWord]]]:
    """Sort groups into lines (top to bottom), then left to right within a line."""
    boxes = [BBox.union_all([w.box for _, w in g]) for g in groups]
    order = sorted(range(len(groups)), key=lambda i: boxes[i].center[1])
    lines: list[list[int]] = []
    for i in order:
        if lines:
            last = boxes[lines[-1][0]]
            if abs(boxes[i].center[1] - last.center[1]) <= 0.5 * max(boxes[i].height, last.height):
                lines[-1].append(i)
                continue
        lines.append([i])
    return [groups[i] for line in lines for i in sorted(line, key=lambda i: boxes[i].x0)]


def _decide(
    group: list[tuple[int, OcrWord]],
    views: Sequence[ViewReading],
    total_weight: float,
    config: ConsensusConfig,
    plausible: Callable[[str], bool],
) -> list[ConsensusWord] | Reading:
    per_view: dict[int, list[OcrWord]] = defaultdict(list)
    for v, word in group:
        per_view[v].append(word)
    text_of: dict[int, str] = {}
    conf_of: dict[int, float] = {}
    for v, view_words in per_view.items():
        view_words.sort(key=lambda w: w.box.x0)
        text_of[v] = " ".join(w.text for w in view_words)
        conf_of[v] = sum(w.confidence for w in view_words) / len(view_words)

    by_text: dict[str, list[int]] = defaultdict(list)
    for v, text in text_of.items():
        by_text[text].append(v)
    numeric_region = sum(any(ch.isdigit() for ch in t) for t in text_of.values()) * 2 > len(text_of)

    def score(text: str) -> float:
        base = sum(views[v].weight * conf_of[v] for v in by_text.get(text, ()))
        bonus = config.plausibility_bonus if numeric_region and plausible(text) else 0.0
        return base * (1.0 + bonus)

    readings = tuple(
        sorted(
            (Reading(t, tuple(views[v].view for v in vs), score(t)) for t, vs in by_text.items()),
            key=lambda r: (-r.score, r.text),
        )
    )
    supports = sorted((len(vs) for vs in by_text.values()), reverse=True)
    best = readings[0]

    if len(by_text) == 1:
        method = "unanimous" if len(text_of) >= 2 else "single_view"
        if (
            method == "single_view"
            and conf_of[next(iter(text_of))] < config.single_view_min_confidence
        ):
            return best
        chosen = best.text
    elif supports[0] >= 2 and supports[0] > supports[1]:
        method = "majority"
        chosen = max(by_text, key=lambda t: (len(by_text[t]), score(t)))
    elif config.character_vote and len(by_text) >= 3:
        chosen = character_vote([(t, score(t)) for t in by_text])
        # The vote may rebuild a text no view produced, or settle on one of the readings
        # (the medoid: the reading closest to all the others).
        method = "character_vote" if chosen not in by_text else "medoid"
    else:
        method = "best_confidence"
        chosen = best.text

    supporters = by_text.get(chosen, [])
    # The views' weighted similarity to the chosen text: over all the page's views (agreement,
    # a view that missed the word counts against it) or over those that read it (seen).
    similar = sum(
        views[v].weight * (1.0 - normalized_edit_distance(chosen, text_of[v])) for v in text_of
    )
    agreement = similar / total_weight
    seen_agreement = similar / sum(views[v].weight for v in text_of)
    voters = [v for v in range(len(views)) if views[v].voter]
    if not voters:
        engine = ""
    elif not any(v in text_of for v in voters):
        engine = "missed"
    else:
        engine = (
            "agree" if all(text_of.get(v) == chosen for v in voters if v in text_of) else "disagree"
        )
    engine_conf = (
        sum(conf_of[v] for v in supporters) / len(supporters)
        if supporters
        else sum(conf_of.values()) / len(conf_of)
    )
    boxes, granularity = _boxes_for(chosen, supporters, per_view, group)
    return [
        ConsensusWord(
            text=token,
            box=box,
            method=method,
            support=len(supporters),
            n_views=len(views),
            agreement=round(agreement, 4),
            engine_confidence=round(engine_conf, 4),
            granularity=granularity,
            readings=readings,
            seen_agreement=round(seen_agreement, 4),
            engine=engine,
        )
        for token, box in zip(chosen.split(" "), boxes, strict=True)
    ]


def _boxes_for(
    chosen: str,
    supporters: list[int],
    per_view: dict[int, list[OcrWord]],
    group: list[tuple[int, OcrWord]],
) -> tuple[list[BBox], str]:
    tokens = chosen.split(" ")
    if supporters:
        # Same text means the same split into words, so word i lines up across views:
        # average the boxes of word i over every supporting view to reduce jitter.
        boxes = []
        for i in range(len(tokens)):
            coords = np.array(
                [
                    [
                        per_view[v][i].box.x0,
                        per_view[v][i].box.y0,
                        per_view[v][i].box.x1,
                        per_view[v][i].box.y1,
                    ]
                    for v in supporters
                ]
            ).mean(axis=0)
            boxes.append(BBox(*map(float, coords)))
        return boxes, "word"
    # A character-voted text came from no single view: split the region's box in proportion
    # to the token lengths and say so.
    region = BBox.union_all([w.box for _, w in group])
    total = sum(len(t) for t in tokens) + (len(tokens) - 1)
    boxes, x = [], region.x0
    for token in tokens:
        width = region.width * len(token) / total
        boxes.append(BBox(x, region.y0, x + width, region.y1))
        x += width + region.width / total
    return boxes, "estimated"


def character_vote(candidates: Sequence[tuple[str, float]]) -> str:
    """Pivot-based character voting over weighted readings of the same region."""
    pivot = min(
        candidates,
        key=lambda c: (
            sum(w * normalized_edit_distance(c[0], t) for t, w in candidates),
            -c[1],
            c[0],
        ),
    )[0]
    substitutions = [defaultdict(float) for _ in pivot]  # position -> {char or "": weight}
    insertions = [defaultdict(float) for _ in range(len(pivot) + 1)]  # gap -> {string: weight}
    for text, weight in candidates:
        position, pending = 0, ""
        for p, c in align(pivot, text):
            if p is None:
                pending += c or ""
                continue
            insertions[position][pending] += weight
            pending = ""
            substitutions[position][c or ""] += weight
            position += 1
        insertions[position][pending] += weight

    out = []
    for i in range(len(pivot) + 1):
        # Ties keep the pivot's own character and prefer "no insertion".
        out.append(max(insertions[i].items(), key=lambda kv: (kv[1], kv[0] == ""))[0])
        if i < len(pivot):
            out.append(max(substitutions[i].items(), key=lambda kv: (kv[1], kv[0] == pivot[i]))[0])
    return "".join(out)
