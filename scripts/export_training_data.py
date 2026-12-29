"""Phase 5 training data (docs/PHASE5_KIT.md, ADR-0047): words, boxes and tags for the LiLT tagger.

    python scripts/fetch_datasets.py --train          # CORD's train split, once
    python scripts/export_training_data.py            # -> var/training/{train,val}.jsonl

Sources, **never anything bench-real evaluates** (its dev and test splits stay unseen):
- **CORD v2 train** (800 receipts): its own word boxes and categories. Value words get a tag
  (`total.total_price` -> TOTAL, `menu.price` -> ITEM_AMOUNT...); key words ("TOTAL") get "O".
- **FATURA's 30 training templates** (`make_bench_real.fatura_templates()["train"]`): FATURA
  boxes whole regions, not words, so the words come from **DocuMind's own OCR** of each image (the
  same reader the tagger sees at run time), and a word is tagged when its centre lies in a
  labelled region and it is part of the value (label words such as "TOTAL", "Date", currency
  codes and rates stay "O"). OCR is slow on CPU: `--fatura-per-template` (default 20: 600 images).

Validation (for choosing the checkpoint): 10% of the CORD receipts (seeded) and 3 of the 30
FATURA templates, so it measures new layouts too. One JSON line per document:
{"id", "source", "words", "boxes" (0-1000), "tags"}.

**Cross-fitting** (ADR-0067, `--halves`): the confidence model learns from CORD train receipts
too, so a tagger that has seen a receipt would make its own agreement look better than it is.
CORD train is split in two halves (`cord_half`, by the calibration cache's key), and two more
sets are written: `var/training-half-a/` (CORD half a, plus all FATURA) and
`var/training-half-b/`. The model trained on half a reads only half b's receipts for the
calibration, and the other way round. FATURA is OCR'd once and shared by all three sets.

`--smoke`: a few documents from CORD's validation split into var/training-smoke/, only to test
the plumbing (scripts/train_lilt.py --smoke); never used to train a real model.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import random
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "var" / "datasets"
spec = importlib.util.spec_from_file_location(
    "make_bench_real", ROOT / "scripts/make_bench_real.py"
)
real = importlib.util.module_from_spec(spec)
sys.modules["make_bench_real"] = real
spec.loader.exec_module(real)

CORD_TAGS = {
    "menu.nm": "ITEM_DESC",
    "menu.sub_nm": "ITEM_DESC",
    "menu.cnt": "ITEM_QTY",
    "menu.sub_cnt": "ITEM_QTY",
    "menu.price": "ITEM_AMOUNT",
    "menu.sub_price": "ITEM_AMOUNT",
    "sub_total.subtotal_price": "SUBTOTAL",
    "sub_total.tax_price": "TAX",
    "total.total_price": "TOTAL",
}
FATURA_TAGS = {
    "SELLER_NAME": "SUPPLIER",
    "NUMBER": "DOC_NUMBER",
    "DATE": "DATE",
    "DUE_DATE": "DUE_DATE",
    "SUB_TOTAL": "SUBTOTAL",
    "TAX": "TAX",
    "TOTAL": "TOTAL",
}
FATURA_PAGE = (595.0, 842.0)  # FATURA's region boxes are PDF points, y measured from the bottom
LABEL_WORD = re.compile(
    r"(?i)^(invoice|date|due|total|sub_total|subtotal|tax|vat|balance|balance_due|id|number|no\.?"
    r"|#|:|eur|usd|gbp|inr|\$|€|£)[:#.]*$"
)
DIGIT_TAGS = {"DOC_NUMBER", "DATE", "DUE_DATE", "SUBTOTAL", "TAX", "TOTAL"}
RATE = re.compile(r"^\(?\d{1,2}(\.\d+)?%\)?:?$")


def norm(box: list[float], width: float, height: float) -> list[int]:
    def s(v: float, size: float) -> int:
        return max(0, min(1000, int(round(1000 * v / size))))

    return [s(box[0], width), s(box[1], height), s(box[2], width), s(box[3], height)]


def reading_order(words: list[dict]) -> list[dict]:
    """Top to bottom by line (centres within half a line height), then left to right."""
    words = sorted(words, key=lambda w: (w["box"][1] + w["box"][3]) / 2)
    lines: list[list[dict]] = []
    for w in words:
        cy, h = (w["box"][1] + w["box"][3]) / 2, max(1.0, w["box"][3] - w["box"][1])
        if lines and abs(cy - lines[-1][0]["cy"]) <= h / 2:
            lines[-1].append(w | {"cy": cy})
        else:
            lines.append([w | {"cy": cy}])
    return [w for line in lines for w in sorted(line, key=lambda w: w["box"][0])]


def cord_rows(parquet: Path, prefix: str) -> list[dict]:
    import pyarrow.parquet as pq

    rows = []
    for k, r in enumerate(pq.read_table(parquet).to_pylist()):
        gt = json.loads(r["ground_truth"])
        size = gt["meta"]["image_size"]
        words = []
        for line in gt["valid_line"]:
            tag = CORD_TAGS.get(line["category"], "O")
            for w in line["words"]:
                q = w["quad"]
                xs, ys = [q["x1"], q["x2"], q["x3"], q["x4"]], [q["y1"], q["y2"], q["y3"], q["y4"]]
                text = w["text"].strip()
                if text:
                    words.append({"text": text, "box": [min(xs), min(ys), max(xs), max(ys)],
                                  "tag": "O" if w.get("is_key") else tag})  # fmt: skip
        words = reading_order(words)
        rows.append(
            {
                "id": f"{prefix}-{k:04d}",
                "source": "cord",
                "words": [w["text"] for w in words],
                "boxes": [norm(w["box"], size["width"], size["height"]) for w in words],
                "tags": [w["tag"] for w in words],
            }
        )
    return rows


def fatura_row(z: zipfile.ZipFile, stem: str, setup) -> dict:
    """OCR one FATURA image with DocuMind's reader, then tag words by the labelled regions."""
    import cv2

    from documind.extraction.tokens import tokens_from_consensus
    from documind.pipeline.photo import read_photo

    gray = cv2.imdecode(
        np.frombuffer(z.read(f"{real.FATURA_ROOT}/images/{stem}.jpg"), np.uint8),
        cv2.IMREAD_GRAYSCALE,
    )
    annotation = json.loads(z.read(f"{real.FATURA_ROOT}/Annotations/Original_Format/{stem}.json"))
    result = read_photo(gray, setup.engine, views=setup.views, voters=setup.voters,
                        voter_weight=setup.voter_weight)  # fmt: skip
    tokens = tokens_from_consensus(result.page.words)
    flat_h, flat_w = result.rectified.image.shape
    to_flat = np.linalg.inv(result.rectified.to_source.matrix)
    src_h, src_w = gray.shape
    regions = []
    for key, tag in FATURA_TAGS.items():
        value = annotation.get(key)
        if not isinstance(value, dict) or "bbox" not in value:
            continue
        (x1, y1), (x2, y2) = value["bbox"]
        corners = []
        for x, y in ((x1, y1), (x2, y2)):
            sx = x * src_w / FATURA_PAGE[0]
            sy = (FATURA_PAGE[1] - y) * src_h / FATURA_PAGE[1]  # PDF y-up -> image y-down
            u, v, w = to_flat @ np.array([sx, sy, 1.0])
            corners.append((u / w, v / w))
        (a, b), (c, d) = corners
        regions.append((tag, min(a, c) - 3, min(b, d) - 3, max(a, c) + 3, max(b, d) + 3))
    tags = []
    for t in tokens:
        cx, cy = t.box.center
        tag = next((g for g, x0, y0, x1, y1 in regions if x0 <= cx <= x1 and y0 <= cy <= y1), "O")
        if tag != "O" and tag != "SUPPLIER" and (LABEL_WORD.match(t.text) or RATE.match(t.text)):
            tag = "O"  # "TOTAL :", "Date:", "USD", "(3.22%):" are not the value
        if tag in DIGIT_TAGS and not any(ch.isdigit() for ch in t.text):
            tag = "O"  # numbers, dates and amounts have digits: "TAX:VAT" is a label word
        tags.append(tag)
    return {
        "id": f"fatura-{stem}",
        "source": "fatura",
        "words": [t.text for t in tokens],
        "boxes": [norm([t.box.x0, t.box.y0, t.box.x1, t.box.y1], flat_w, flat_h) for t in tokens],
        "tags": tags,
    }


def fatura_rows(templates: list[int], per_template: int, workers: int) -> list[dict]:
    from documind.pipeline.process import LazyEngine, _engine

    engine = LazyEngine()
    stems = [
        f"Template{t}_Instance{i}"
        for t in templates
        for i in sorted(random.Random(f"train-{t}").sample(range(200), per_template))
    ]
    try:
        setup = _engine(engine)
        with zipfile.ZipFile(real.FATURA_ZIP) as z, ThreadPoolExecutor(workers) as pool:
            rows = []
            for k, row in enumerate(pool.map(lambda s: fatura_row(z, s, setup), stems), 1):
                rows.append(row)
                if k % 25 == 0:
                    print(f"  FATURA {k}/{len(stems)} OCR'd", flush=True)
    finally:
        engine.close()
    return rows


def cord_half(part: int, index: int) -> str:
    """ "a" or "b" for CORD train receipt `index` of `train-<part>.parquet`: a fixed hash of the
    key the calibration cache uses (`build_calibration.cord_train_docs`), so both scripts agree."""
    key = f"cord-train-{part}-{index:03d}"
    return "ab"[hashlib.sha256(key.encode()).digest()[0] % 2]


def split(rows: list[dict], seed: int = 20261030) -> tuple[list[dict], list[dict]]:
    """Shuffled with a fixed seed; the first 10% for validation."""
    rows = list(rows)
    random.Random(seed).shuffle(rows)
    n_val = len(rows) // 10
    return rows[n_val:], rows[:n_val]


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fatura-per-template", type=int, default=20)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--no-fatura", action="store_true", help="CORD only (no OCR needed)")
    parser.add_argument("--smoke", action="store_true", help="plumbing test only (see docstring)")
    parser.add_argument(
        "--halves", action="store_true", help="also the two cross-fitting sets (ADR-0067)"
    )
    args = parser.parse_args()

    if args.smoke:
        rows = cord_rows(DATA / "cord-v2" / "validation.parquet", "smoke")[:6]
        write(ROOT / "var" / "training-smoke" / "train.jsonl", rows[:4])
        write(ROOT / "var" / "training-smoke" / "val.jsonl", rows[4:])
        print("smoke data: 4 train, 2 val (CORD validation: plumbing only, never a real model)")
        return 0

    parts = sorted((DATA / "cord-v2").glob("train-*.parquet"))
    if not parts:
        print("CORD train missing: python scripts/fetch_datasets.py --train", file=sys.stderr)
        return 1
    cord = [row for k, p in enumerate(parts) for row in cord_rows(p, f"cord-train{k}")]
    fatura_train, fatura_val = [], []
    if not args.no_fatura:
        templates = real.fatura_templates()["train"]
        val_templates = sorted(random.Random(20261030).sample(templates, 3))
        fit_templates = [t for t in templates if t not in val_templates]
        print(f"FATURA: OCR of {len(templates) * args.fatura_per_template} images", flush=True)
        fatura_train = fatura_rows(fit_templates, args.fatura_per_template, args.workers)
        fatura_val = fatura_rows(val_templates, args.fatura_per_template, args.workers)
    sets = {"training": cord}
    if args.halves:
        for half in "ab":
            sets[f"training-half-{half}"] = [r for r in cord if half_of(r["id"]) == half]
    for name, rows in sets.items():
        train, val = split(rows)
        train, val = train + fatura_train, val + fatura_val
        write(ROOT / "var" / name / "train.jsonl", train)
        write(ROOT / "var" / name / "val.jsonl", val)
        tags = {}
        for r in train:
            for t in r["tags"]:
                tags[t] = tags.get(t, 0) + 1
        print(f"{name}: train {len(train)} documents, val {len(val)} "
              f"(CORD {len(rows)}); word tags: {dict(sorted(tags.items()))}")  # fmt: skip
    return 0


def half_of(row_id: str) -> str:
    """The half of an exported CORD row ("cord-train<part>-<index>")."""
    part, index = row_id.removeprefix("cord-train").split("-")
    return cord_half(int(part), int(index))


if __name__ == "__main__":
    sys.exit(main())
