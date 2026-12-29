"""Learn what may be trimmed from the edges of an item name (docs/NAME_EDGES_DESIGN.md).

    python scripts/fetch_datasets.py --train    # CORD's train split, once
    python scripts/build_name_edges.py          # -> src/documind/lexicon/name_edges.json

Three things are learned, none typed in:
- **Edge symbols real names use** ("[RICHE] ...", "* MINERAL WATER"): the symbols that start or
  end a CORD **train** item name at least MIN_SYMBOL times. Other symbols at a name's edge ("|",
  "�") are OCR marks.
- **G, the column gap**: words of one true name are never further apart than G character widths.
  Fitted on dev data: the largest gap between two words of a gold name, on rows matched by
  amount, plus one character width.
- **A, the agreement of a mark**: a word with no letter or digit at a name's edge is dropped when
  its OCR agreement is below A. A is the lowest agreement of such a word that belongs to a gold
  name on dev (0 when there is none: then only the symbol rule drops marks).
Dev data: the 25 bench-v1 dev receipt photos (cached by scripts/build_calibration.py) and
bench-real dev's 100 CORD receipts (OCR'd once here, cached as name_edges_cord_dev.json).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CORD = ROOT / "var" / "datasets" / "cord-v2"
CACHE = ROOT / "var" / "calibration" / "tesseract+rapid-w2"
OUT = ROOT / "src" / "documind" / "lexicon" / "name_edges.json"
MIN_SYMBOL = 3
SYMBOLS = re.compile(r"^[^\w\s]+|[^\w\s]+$")


def edge_symbols() -> tuple[Counter, Counter]:
    import pyarrow.parquet as pq

    starts, ends = Counter(), Counter()
    for path in sorted(CORD.glob("train-*.parquet")):
        for row in pq.read_table(path, columns=["ground_truth"]).to_pylist():
            for line in json.loads(row["ground_truth"])["valid_line"]:
                if line["category"] not in ("menu.nm", "menu.sub.nm") or not line["words"]:
                    continue
                first, last = line["words"][0]["text"], line["words"][-1]["text"]
                if m := re.match(r"[^\w\s]+", first):
                    starts.update(m[0])
                if m := re.search(r"[^\w\s]+$", last):
                    ends.update(m[0])
    return starts, ends


def cord_dev_outputs() -> list[dict]:
    """Each CORD dev receipt's words (as DocuMind read them) and its gold, OCR'd once. Saved
    after every receipt, so an interrupted run resumes; a receipt whose OCR fails (a timeout on
    a busy machine) is retried on the next run."""
    from documind.extraction.extract import ExtractionSettings
    from documind.pipeline.process import LazyEngine, process_bytes

    path = CACHE / "name_edges_cord_dev.json"
    done = {d["id"]: d for d in json.loads(path.read_text())} if path.exists() else {}
    manifest = ROOT / "eval" / "manifests" / "bench-real-dev.jsonl"
    entries = [json.loads(x) for x in manifest.read_text().splitlines()]
    cord = [e for e in entries if e["group"] == "cord"]
    engine = LazyEngine()
    try:
        for entry in (e for e in cord if e["id"] not in done):
            settings = ExtractionSettings(
                date_order="DMY", today=dt.date(2026, 12, 31), **entry.get("settings", {})
            )
            try:
                result = process_bytes((ROOT / entry["path"]).read_bytes(), settings, engine)
            except Exception as e:  # noqa: BLE001 - retried on the next run
                print(f"  skipped {entry['id']}: {e}", flush=True)
                continue
            gold = json.loads((ROOT / entry["gold"]).read_text())["documents"][0]
            done[entry["id"]] = {
                "id": entry["id"],
                "settings": entry.get("settings", {}),
                "words": result.to_dict()["words"],
                "gold": gold["line_items"],
            }
            path.write_text(json.dumps(list(done.values())))
            print(f"  ocr {entry['id']} ({len(done)}/{len(cord)})", flush=True)
    finally:
        engine.close()
    missing = [e["id"] for e in cord if e["id"] not in done]
    if missing:
        raise SystemExit(f"OCR failed for {missing}: run again to retry them")
    return [done[e["id"]] for e in cord]


def bench_v1_outputs() -> list[dict]:
    manifest = ROOT / "eval" / "manifests" / "bench-v1-dev.jsonl"
    entries = [json.loads(x) for x in manifest.read_text().splitlines()]
    results = json.loads((CACHE / "bench_v1_dev.json").read_text())
    out = []
    for entry, outs in zip(entries, results, strict=True):
        if entry["group"] == "receipt_photo":
            gold = json.loads((ROOT / entry["gold"]).read_text())["documents"][0]
            out.append({"id": entry["id"], "settings": {}, "words": outs[0]["words"],
                        "gold": gold["line_items"]})  # fmt: skip
    return out


def rows(doc: dict):
    """(description tokens, gold name) for each row matched by amount, read with trimming off."""
    from documind.domain.geometry import BBox
    from documind.extraction import name_edges
    from documind.extraction.extract import ExtractionSettings, extract_fields
    from documind.extraction.tokens import Token

    size = 2000.0
    tokens = [
        Token(
            f"t{i}",
            w["text"],
            BBox(*(w["bbox"][k] * size for k in ("x0", "y0", "x1", "y1"))),
            w["ocr_agreement"],
            w["read_by"],
        )  # fmt: skip
        for i, w in enumerate(doc["words"])
    ]
    by_box = {t.box: t for t in tokens}
    original, name_edges.model = name_edges.model, lambda: None
    try:
        settings = ExtractionSettings(
            date_order="DMY", today=dt.date(2026, 12, 31), **doc["settings"]
        )
        items = extract_fields(tokens, size, size, settings).line_items
    finally:
        name_edges.model = original
    gold: dict[str, list[str]] = {}
    for g in doc["gold"]:
        if g.get("amount") is not None and g.get("description"):
            gold.setdefault(f"{float(g['amount']):.2f}", []).append(g["description"])
    for item in items:
        key = None if item.amount is None else f"{float(item.amount):.2f}"
        if key in gold and gold[key]:
            words = [by_box[e.box] for e in item.evidence if e.role == "description"]
            if words:
                yield words, gold[key].pop(0)


def fit(docs: list[dict]) -> dict:
    from documind.extraction.name_edges import char_width

    inside, marks = [], []
    for doc in docs:
        for words, name in rows(doc):
            real = {w.casefold() for w in name.split()}
            width = char_width(words)
            for a, b in zip(words, words[1:], strict=False):
                if a.text.casefold() in real and b.text.casefold() in real and width:
                    inside.append((b.box.x0 - a.box.x1) / width)
            for t in (words[0], words[-1]):
                if not any(c.isalnum() for c in t.text) and t.text.casefold() in real:
                    marks.append(t.agreement)
    return {
        "gap": round(max(inside) + 1.0, 2),
        "agreement": round(min(marks) - 1e-3, 3) if marks else 0.0,
        "fit": {
            "gaps_inside_names": len(inside),
            "largest": round(max(inside), 2),
            "marks_in_names": len(marks),
        },  # fmt: skip
    }


def main() -> int:
    starts, ends = edge_symbols()
    learned = fit(bench_v1_outputs() + cord_dev_outputs())
    data = {
        "source": "edge symbols: CORD v2 train item names; gap and agreement: bench-v1 dev "
        "receipt photos (25) and bench-real dev CORD receipts (100)",
        "start_symbols": "".join(sorted(c for c, n in starts.items() if n >= MIN_SYMBOL)),
        "end_symbols": "".join(sorted(c for c, n in ends.items() if n >= MIN_SYMBOL)),
        **learned,
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(data, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--cache"]:
        cord_dev_outputs()
    else:
        sys.exit(main())
