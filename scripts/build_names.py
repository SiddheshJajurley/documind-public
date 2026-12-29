"""Learn what DocuMind needs to correct item and supplier names (docs/WORD_UNDERSTANDING_DESIGN.md,
fix 3b): a vocabulary (which words exist, how common) and a confusion model (how the OCR misreads
letters). Nothing here is typed in by hand.

    python scripts/fetch_datasets.py --train    # CORD's train split, once
    python scripts/build_names.py      # -> src/documind/lexicon/{vocabulary,confusion}.json

Vocabulary (`vocabulary.json`), from training data and an open word list only:
- words of item names in CORD v2 **train** (`menu.nm`, `menu.sub.nm`), with their counts;
- SCOWL (var/datasets/scowl, levels 10-50: common English words and their inflections, capitalized
  words such as "Greek", abbreviations such as "incl" and "kg"), with its
  level as a rough frequency; its copyright notice ships as src/documind/lexicon/SCOWL-COPYRIGHT;
- unit suffixes seen after a number in CORD train ("600ml", "250gr"), at least MIN_UNIT times.
Our own generators' item names are never read, so the synthetic measurement is not memory.

Confusion (`confusion.json`), from our synthetic documents with known text, OCR'd by the default
setup and cached by scripts/build_calibration.py (var/calibration/<setup>/):
- the 60 E15 scans (invoices 100-109 x 6 damages): an OCR word is paired with the text-layer word
  under it (box overlap >= 0.5);
- 80 receipt photos made here (seeds 9000-9009 under
  E25's 8 photo scenarios, cached as names_photos.json): words are paired by aligning the page's
  word sequence.
The margin a correction needs (extraction.names) is fitted on dev data: the 25 bench-v1 dev
receipt photos and bench-real dev's 100 CORD receipts (run through the pipeline once, cached as
names_cord_dev.json). It is the smallest lead at which no right word there is made wrong.
Each pair that differs by 1-2 edits is aligned letter by letter and counted: kept, substituted
("l" read as "!"), dropped, or inserted. The receipt photos measured by fix 3b (E25: seeds
300-307) are not used.
"""

from __future__ import annotations

import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from documind.text.align import align, levenshtein  # noqa: E402

CORD = ROOT / "var" / "datasets" / "cord-v2"
SCOWL = ROOT / "var" / "datasets" / "scowl" / "scowl-2020.12.07"
CACHE = ROOT / "var" / "calibration" / "tesseract+rapid-w2"
OUT = ROOT / "src" / "documind" / "lexicon"
SCOWL_LEVELS = (10, 20, 35, 40, 50)
ABBREVIATION_LEVELS = (55, 60, 70)
MIN_UNIT = 4
NAME_CATEGORIES = ("menu.nm", "menu.sub.nm")
WORD = re.compile(r"[a-z]+")


def cord_words() -> tuple[Counter, Counter]:
    import pyarrow.parquet as pq

    words, units = Counter(), Counter()
    for path in sorted(CORD.glob("train-*.parquet")):
        for row in pq.read_table(path, columns=["ground_truth"]).to_pylist():
            for line in json.loads(row["ground_truth"])["valid_line"]:
                for w in line["words"]:
                    text = w["text"].lower()
                    if line["category"] in NAME_CATEGORIES:
                        words.update(x for x in WORD.findall(text) if len(x) >= 2)
                    m = re.fullmatch(r"\d+([a-z]{2,4})", text.strip(".,"))
                    if m:
                        units[m[1]] += 1
    return words, units


def letters(words: Counter) -> Counter:
    """Letter counts over words, with "$" for a word's end."""
    counts: Counter = Counter()
    for word, n in words.items():
        for c in word + "$":
            counts[c] += n
    return counts


def scowl_words() -> dict[str, int]:
    """word -> its lowest SCOWL level (10 = most common)."""
    level_of: dict[str, int] = {}
    for level in SCOWL_LEVELS:
        for kind in (
            f"{variety}-{part}"
            for variety in ("english", "american", "british")
            for part in ("words", "upper", "abbreviations")
        ):
            path = SCOWL / "final" / f"{kind}.{level}"
            if not path.exists():
                continue
            for word in path.read_text(encoding="latin-1").split():
                word = word.lower()
                if word.isascii() and word.isalpha() and len(word) >= 2:
                    level_of.setdefault(word, level)
    # Abbreviations ("incl", "approx") are short lists that start at level 55: read to 70, as 50.
    for level in ABBREVIATION_LEVELS:
        for variety in ("english", "american", "british"):
            path = SCOWL / "final" / f"{variety}-abbreviations.{level}"
            if path.exists():
                for word in path.read_text(encoding="latin-1").split():
                    word = word.lower().rstrip(".")
                    if word.isascii() and word.isalpha() and len(word) >= 2:
                        level_of.setdefault(word, SCOWL_LEVELS[-1])
    return level_of


def _box(b: dict) -> tuple[float, float, float, float]:
    return b["x0"], b["y0"], b["x1"], b["y1"]


def _iou(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    inter = max(0.0, w) * max(0.0, h)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def _truth_words(pdf: bytes) -> list:
    from documind.pdf.text_layer import read_pdf_page

    return read_pdf_page(pdf, 0, 72)[1]


def scan_pairs() -> list[tuple[str, str]]:
    from documind.synth.invoice import make_invoice

    outs = json.loads((CACHE / "scans.json").read_text())
    seeds = [s for _ in range(6) for s in range(100, 110)]  # build_calibration.scan_docs order
    truths = {s: _truth_words(make_invoice(s).pdf) for s in set(seeds)}
    pairs = []
    for seed, out in zip(seeds, outs, strict=True):
        boxes = [(t.text, (t.box.x0, t.box.y0, t.box.x1, t.box.y1)) for t in truths[seed]]
        for word in out["words"]:
            ob = _box(word["bbox"])
            text, box = max(boxes, key=lambda t: _iou(ob, t[1]))
            if _iou(ob, box) >= 0.5:
                pairs.append((text, word["text"]))
    return pairs


def photo_pairs() -> list[tuple[str, str]]:
    from documind.synth.receipt import make_receipt

    manifest = ROOT / "eval" / "manifests" / "bench-v1-dev.jsonl"
    entries = [json.loads(x) for x in manifest.read_text().splitlines()]
    results = json.loads((CACHE / "bench_v1_dev.json").read_text())
    pairs = []
    for entry, outs in zip(entries, results, strict=True):
        if entry["group"] != "receipt_photo":
            continue
        seed = int(re.match(r"rcp-photo-(\d+)-", entry["id"])[1])
        truth = [t.text for t in _truth_words(make_receipt(seed).pdf)]
        pairs += _sequence_pairs(truth, [w["text"] for out in outs for w in out["words"]])
    return pairs


PHOTO_SEEDS = range(9000, 9010)


def _photo(seed: int, scenario) -> bytes:
    """As E25 makes its photos (experiments/E25-ocr-bakeoff/run.py), with other seeds."""
    import random

    import cv2

    from documind.pdf.text_layer import read_pdf_page
    from documind.synth.photo import PhotoConditions, photograph
    from documind.synth.receipt import make_receipt

    rng = random.Random(seed)
    conditions = PhotoConditions(
        **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
        | {
            "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
            "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
        }
    )
    pdf = make_receipt(seed, inline_quantities=seed % 2 == 1).pdf
    gray, _ = read_pdf_page(pdf, 0, 300)
    return cv2.imencode(".jpg", photograph(gray, conditions, seed=seed).image)[1].tobytes()


def _sequence_pairs(truth: list[str], ocr: list[str]) -> list[tuple[str, str]]:
    matcher = difflib.SequenceMatcher(
        None, [t.lower() for t in truth], [o.lower() for o in ocr], autojunk=False
    )
    pairs = []
    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        if op == "equal" or (op == "replace" and a1 - a0 == b1 - b0):
            pairs += zip(truth[a0:a1], ocr[b0:b1], strict=True)
    return pairs


def generated_photo_pairs() -> list[tuple[str, str]]:
    import importlib.util

    from documind.pipeline.process import LazyEngine, process_bytes
    from documind.synth.receipt import make_receipt

    spec = importlib.util.spec_from_file_location(
        "e18", ROOT / "experiments" / "E18-field-extraction" / "run.py"
    )
    e18 = importlib.util.module_from_spec(spec)
    sys.modules["e18"] = e18
    spec.loader.exec_module(e18)
    docs = [(seed, s) for s in e18.PHOTO_SCENARIOS for seed in PHOTO_SEEDS]
    path = CACHE / "names_photos.json"
    if not path.exists():
        engine = LazyEngine()
        try:
            words = []
            for k, (seed, scenario) in enumerate(docs):
                out = process_bytes(_photo(seed, scenario), settings=e18.SETTINGS, engine=engine)
                words.append([w["text"] for w in out.to_dict()["words"]])
                print(f"  ocr {k + 1}/{len(docs)}", flush=True)
        finally:
            engine.close()
        path.write_text(json.dumps(words))
    pairs = []
    for (seed, _), ocr in zip(docs, json.loads(path.read_text()), strict=True):
        truth = [
            t.text for t in _truth_words(make_receipt(seed, inline_quantities=seed % 2 == 1).pdf)
        ]
        pairs += _sequence_pairs(truth, ocr)
    return pairs


def confusion(pairs: list[tuple[str, str]]) -> dict:
    counts: Counter = Counter()
    misread = 0
    for truth, ocr in pairs:
        truth, ocr = truth.lower(), ocr.lower()
        if not any(c.isalpha() for c in truth):
            continue  # names only: amounts and dates have their own parsers
        distance = levenshtein(truth, ocr)
        if distance > 2:
            continue  # a pairing mistake more likely than a misread
        misread += distance > 0
        for t, o in align(truth, ocr):
            counts[f"{t or ''}>{o or ''}"] += 1
    return {"pairs": len(pairs), "misread_words": misread, "counts": dict(counts.most_common())}


def cord_dev_corrections() -> list[dict]:
    """Every word the corrector changes at margin 0 on bench-real dev's 100 CORD receipts, run
    through the whole pipeline (so with the engines' readings), with its lead and how it compares
    with the gold item names: "fix" (the new word is in them and the old one is not), "harm" (the
    reverse) or "neutral". Cached as names_cord_dev.json: the OCR takes about half an hour."""
    path = CACHE / "names_cord_dev.json"
    if path.exists():
        return json.loads(path.read_text())
    import dataclasses
    import datetime as dt

    from documind.extraction import names
    from documind.extraction.extract import ExtractionSettings
    from documind.pipeline.process import LazyEngine, process_bytes

    base = names.model()
    original_model, original_best = names.model, names.best_word
    names.model = lambda: dataclasses.replace(base, margin=0.0)
    changes: list[dict] = []

    def logged(text: str, readings=()) -> str | None:
        out = original_best(text, readings)
        if out is not None:
            changes.append({"read": text, "to": out, "lead": names.ranked(text, readings)[0]})
        return out

    names.best_word = logged
    manifest = ROOT / "eval" / "manifests" / "bench-real-dev.jsonl"
    entries = [json.loads(x) for x in manifest.read_text().splitlines()]
    engine = LazyEngine()
    out = []
    try:
        for entry in (e for e in entries if e["group"] == "cord"):
            settings = ExtractionSettings(
                date_order="DMY", today=dt.date(2026, 12, 31), **entry.get("settings", {})
            )
            changes.clear()
            process_bytes((ROOT / entry["path"]).read_bytes(), settings=settings, engine=engine)
            gold = json.loads((ROOT / entry["gold"]).read_text())["documents"][0]
            words = {
                w.strip(names.EDGE).casefold()
                for item in gold["line_items"]
                for w in (item.get("description") or "").split()
            }
            for c in changes:
                before = c["read"].strip(names.EDGE).casefold() in words
                after = c["to"].strip(names.EDGE).casefold() in words
                kind = (
                    "fix" if after and not before else "harm" if before and not after else "neutral"
                )
                out.append({"id": entry["id"], **c, "outcome": kind})
            print(f"  {entry['id']}: {len(changes)} changes", flush=True)
    finally:
        engine.close()
        names.model, names.best_word = original_model, original_best
    path.write_text(json.dumps(out, indent=1))
    return out


def fit_margin(pairs: list[tuple[str, str]], real: list[dict]) -> tuple[float, dict]:
    """The lead a correction needs: 0 (the Bayes rule), raised above every lead that changed a
    dev word wrongly: on the bench-v1 dev photos (`pairs`, a change to anything but the true
    word) and on bench-real dev's CORD receipts (`real`, a right word made wrong)."""
    from documind.extraction import names

    names.model.cache_clear()
    leads = []
    for truth, ocr in pairs:
        if levenshtein(truth.lower(), ocr.lower()) > 2:
            continue  # the alignment paired two different words
        best = names.ranked(ocr)
        if best is not None:
            leads.append((best[0], "fix" if best[1] == truth.strip(names.EDGE).lower() else "harm"))
    leads += [(c["lead"], c["outcome"]) for c in real]
    harms = [lead for lead, kind in leads if kind == "harm"]
    margin = max([0.0, *(lead + 1e-6 for lead in harms)])
    names.model.cache_clear()
    kept = Counter(kind for lead, kind in leads if lead >= margin)
    return margin, {"changes_at_0": dict(Counter(k for _, k in leads)), "kept": dict(kept)}


def main() -> int:
    if len(list(CORD.glob("train-*.parquet"))) != 4 or not SCOWL.exists():
        print("needs CORD train (fetch_datasets.py --train) and SCOWL in var/datasets/scowl")
        return 1
    cord, units = cord_words()
    scowl = scowl_words()
    vocabulary = {
        "source": "CORD v2 train item names (CC BY 4.0) + SCOWL 2020.12.07 levels 10-50",
        "cord_counts": dict(cord.most_common()),
        "scowl_level": {
            str(level): " ".join(sorted(w for w, lv in scowl.items() if lv == level))
            for level in SCOWL_LEVELS
        },  # fmt: skip
        "unit_suffixes": sorted(u for u, n in units.items() if n >= MIN_UNIT),
        # An unknown word's probability: how often a real item-name word (CORD train) is not
        # an English word, times how likely its letters are (letter frequencies of those names).
        "unknown_rate": sum(n for w, n in cord.items() if w not in scowl) / sum(cord.values()),
        "letter_counts": dict(letters(cord).most_common()),
    }
    (OUT / "vocabulary.json").write_text(json.dumps(vocabulary, ensure_ascii=False) + "\n")
    (OUT / "SCOWL-COPYRIGHT").write_text((SCOWL / "Copyright").read_text(encoding="latin-1"))
    print(
        f"vocabulary: {len(cord)} CORD words, {len(scowl)} SCOWL words, "
        f"units {vocabulary['unit_suffixes']}"
    )

    model = {
        "source": "E15 scans (60) and receipt photos seeds 9000-9009 x 8 scenarios (80); "
        "default OCR setup. Margin fitted on bench-v1 dev receipt photos (25) and bench-real dev "
        "CORD receipts (100)."
    }
    model |= confusion(scan_pairs() + generated_photo_pairs())
    path = OUT / "confusion.json"
    path.write_text(json.dumps(model, indent=0) + "\n")  # no margin yet: nothing is corrected
    model["margin"], fit = fit_margin(photo_pairs(), cord_dev_corrections())
    path.write_text(json.dumps(model, indent=0) + "\n")
    print(f"margin {model['margin']}: {fit}")
    edits = {k: v for k, v in model["counts"].items() if k[0] != k[-1] or len(k) != 3}
    print(f"confusion: {model['pairs']} pairs, {model['misread_words']} misread words")
    print("  top edits:", list(edits.items())[:20])
    return 0


if __name__ == "__main__":
    sys.exit(main())
