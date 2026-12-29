"""Learn when a photo's numbers are too badly read to use, from real receipts (ADR-0059).

    python scripts/readability_study.py --n 200   # OCR of 200 CORD train photos (about 1 hour)
    python scripts/build_readability.py           # -> src/documind/lexicon/readability.json

Per photo, the feature is the mean **seen agreement** of its words with a digit: how much the OCR
views that read each word agree with the chosen text (a view that missed the word abstains;
`ConsensusWord.seen_agreement`). A photo is **bad** when fewer than BAD_SHARE of its numbers
that match a labelled CORD word are right: compared by value, so "12.000" and "12,000" agree.
The threshold is the one that best separates bad photos from the rest (Youden's J: share of bad
photos caught minus share of good photos flagged). CORD train only; never dev or test.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "var" / "calibration" / "readability_cord_train.jsonl"
OUT = ROOT / "src" / "documind" / "lexicon" / "readability.json"
BAD_SHARE = 0.7  # a photo with fewer of its numbers right than this is worth a retake
MIN_NUMBERS = 3  # photos with fewer labelled numbers say too little


def same_value(text: str, gold: str) -> bool:
    a, b = text.replace(" ", ""), gold.replace(" ", "")
    if a == b:
        return True
    da, db = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    if da and da == db:
        return True  # "12.000" and "12,000": the same amount, another separator
    # "65.000" against "65,000.00": the same amount with its cents written out
    return bool(da) and (
        (db == da + "00" and re.search(r"[.,]\d{2}$", b) is not None)
        or (da == db + "00" and re.search(r"[.,]\d{2}$", a) is not None)
    )


def seen_agreement(word: dict, main_views: list[str], voter_weight: float) -> float:
    """As `consensus._decide` computes it, for the region's best reading that contains the
    word (the study stored each word with its region's readings)."""
    from documind.text.align import normalized_edit_distance

    chosen = next((t for t, _ in word["readings"] if word["text"] in t.split()), word["text"])
    total = agree = 0.0
    for text, views in word["readings"]:
        for view in views:
            weight = 1.0 if view in main_views else voter_weight
            total += weight
            agree += weight * (1.0 - normalized_edit_distance(chosen, text))
    return agree / total if total else 0.0


def main() -> int:
    photos = []
    for line in STUDY.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if not r["words"]:
            continue
        seen = [seen_agreement(w, r["main_views"], r["voter_weight"]) for w in r["words"]]
        labelled = [same_value(w["text"], w["gold"]) for w in r["words"] if w["gold"] is not None]
        if len(labelled) >= MIN_NUMBERS:
            photos.append((statistics.mean(seen), sum(labelled) / len(labelled) < BAD_SHARE))
    bad = [m for m, is_bad in photos if is_bad]
    good = [m for m, is_bad in photos if not is_bad]
    best = None
    for t in sorted({round(m, 2) for m, _ in photos}):
        caught = sum(m < t for m in bad) / len(bad)
        flagged = sum(m < t for m in good) / len(good)
        if best is None or caught - flagged > best[0]:
            best = (caught - flagged, t, caught, flagged)
    _, threshold, caught, flagged = best
    data = {
        "source": "CORD train, 200 photos (scripts/readability_study.py, build_readability.py)",
        "min_mean_seen_agreement": threshold,
        "photos": len(photos),
        "bad_photos": len(bad),
        "bad_means_fewer_right_than": BAD_SHARE,
        "bad_caught": round(caught, 3),
        "good_flagged": round(flagged, 3),
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
