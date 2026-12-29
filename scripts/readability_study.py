"""Read CORD **train** photos and record, for every word with a digit, what each OCR view read and
whether the word is right, to learn the readability thresholds from real receipts
(docs/UNREADABLE_NUMBERS_DESIGN.md, part 2; ADR-0059).

    python scripts/readability_study.py --n 200    # -> var/calibration/readability_cord_train.jsonl

One JSON line per photo, written as soon as it is read, so an interrupted run resumes. One
progress line per photo (time, k/N, seconds, time left).

"Right": the word's box, mapped back onto the photo, overlaps a CORD word box (most of the
smaller box) whose text is the same once spaces are removed. CORD labels every word.
CORD train is CC BY 4.0 and reserved for learning (scripts/make_bench_real.py); dev and test are
never used here.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "var" / "calibration" / "readability_cord_train.jsonl"
SEED = 20261105


def photos(n: int) -> list[tuple[str, bytes, dict]]:
    import glob

    import pyarrow.parquet as pq

    rows = []
    for path in sorted(glob.glob(str(ROOT / "var/datasets/cord-v2/train-*.parquet"))):
        table = pq.read_table(path, columns=["image", "ground_truth"]).to_pylist()
        rows += [(f"{Path(path).stem}-{k:03d}", r) for k, r in enumerate(table)]
    random.Random(SEED).shuffle(rows)
    return [(key, r["image"]["bytes"], json.loads(r["ground_truth"])) for key, r in rows[:n]]


def gold_words(gt: dict) -> list[tuple[str, tuple[float, float, float, float]]]:
    out = []
    for line in gt["valid_line"]:
        for w in line["words"]:
            q = w["quad"]
            xs, ys = (q["x1"], q["x2"], q["x3"], q["x4"]), (q["y1"], q["y2"], q["y3"], q["y4"])
            out.append((w["text"], (min(xs), min(ys), max(xs), max(ys))))
    return out


def _overlap(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if smaller > 0 else 0.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=200)
    args = parser.parse_args()

    from documind.ingestion.images import decode_image
    from documind.pipeline.photo import read_photo
    from documind.pipeline.process import LazyEngine

    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        done = {json.loads(x)["id"] for x in OUT.read_text(encoding="utf-8").splitlines() if x}
    todo = [p for p in photos(args.n) if p[0] not in done]
    engine = LazyEngine()
    started = time.perf_counter()
    try:
        setup = engine()
        for k, (key, data, gt) in enumerate(todo, 1):
            t0 = time.perf_counter()
            try:
                image = decode_image(data)  # as the pipeline decodes an upload
                result = read_photo(
                    image, setup.engine, views=setup.views, voters=setup.voters,
                    voter_weight=setup.voter_weight,
                )  # fmt: skip
            except Exception as e:  # noqa: BLE001 - retried on the next run
                print(f"{dt.datetime.now():%H:%M:%S} skipped {key}: {e}", flush=True)
                continue
            gold = gold_words(gt)
            main_views = [v.name for v in result.page.views]
            words = []
            for w in result.page.words:
                if not any(ch.isdigit() for ch in w.text):
                    continue
                _, box = result.rectified.to_source.map_box(w.box)
                b = (box.x0, box.y0, box.x1, box.y1)
                over = [(t, _overlap(b, g)) for t, g in gold]
                text, best = max(over, key=lambda x: x[1], default=("", 0.0))
                words.append({
                    "text": w.text, "method": w.method, "agreement": w.agreement,
                    "support": w.support, "n_views": w.n_views,
                    "engine_confidence": w.engine_confidence,
                    "readings": [[r.text, list(r.views)] for r in w.readings],
                    "gold": text if best >= 0.5 else None,
                    "right": best >= 0.5 and text.replace(" ", "") == w.text.replace(" ", ""),
                })  # fmt: skip
            r = result.readability
            line = {
                "id": key,
                "main_views": main_views,
                "voter_weight": setup.voter_weight,
                "text_height_px": result.page.quality.text_height_px,
                "action": r.action.value,
                "reasons": list(r.reasons),
                "words": words,
            }
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
            elapsed = time.perf_counter() - started
            print(
                f"{dt.datetime.now():%H:%M:%S} [{k}/{len(todo)}] {key}"
                f" {time.perf_counter() - t0:.0f}s, {len(words)} numbers | about"
                f" {elapsed / k * (len(todo) - k) / 60:.0f} min left",
                flush=True,
            )
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
