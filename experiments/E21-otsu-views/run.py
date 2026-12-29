"""E21: should every page also be read through two Otsu-binarized views?

    python experiments/E21-otsu-views/run.py [--workers 3]

Found on the review page (photo rcp-photo-1100): faint, thin Courier amounts ("2.52", "11.15",
"7.13", "11.01") were read as "Zoe", "aba it)", "Hels" and "1101" by both planned views, and the
photo was told to retake although it is sharp. Thresholding the page globally (Otsu, after a
light blur) read every one of them. But E15 found that binarizing *noisy* pages can be very
harmful, so this measures before deciding.

Two policies, the same documents, the full pipeline (including the amount re-read):
- off: the planned views, as now;
- on: the planned views plus `otsu` and `otsu_sparse` (imaging.views.ADD_OTSU_VIEWS).

Documents: the 64 E18/E19 receipt photos and the 40 OCR'd documents of bench-v0 dev (20 scans,
20 photos). Reported per group and policy: field outcomes (right / wrong / missing), line items
(rows exact, items verified, verified but wrong), decisions, accepted with a wrong field, and
seconds per document.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from documind.evaluation.fields import FIELD_TYPES, score_field
from documind.imaging import views
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import process_bytes
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).parent
ROOT = HERE.parents[1]
e18 = _load("e18", HERE.parent / "E18-field-extraction" / "run.py")
OUT = HERE / "output"


def photo_bytes(scenario: PhotoConditions, seed: int) -> bytes:
    import cv2

    rng = random.Random(seed)
    conditions = PhotoConditions(
        **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
        | {
            "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
            "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
        }
    )
    gray, _ = read_pdf_page(make_receipt(seed).pdf, 0, 300)
    ok, data = cv2.imencode(".jpg", photograph(gray, conditions, seed=seed).image)
    return data.tobytes()


def documents() -> list[dict]:
    docs = []
    for scenario in e18.PHOTO_SCENARIOS:
        for seed in range(300, 308):
            gold = e18.truth_of_receipt(seed)
            fields = {k: str(v) if v is not None else None for k, v in gold.items()}
            docs.append(
                {
                    "group": f"e19:{scenario.name}",
                    "id": f"{scenario.name}-{seed}",
                    "data": photo_bytes(scenario, seed),
                    "fields": fields,
                    "items": [f"{i.amount:.2f}" for i in make_receipt(seed).items],
                }
            )
    manifest = ROOT / "eval" / "manifests" / "bench-v0-dev.jsonl"
    for line in manifest.read_text().splitlines():
        entry = json.loads(line)
        if entry["id"].startswith("inv-pdf"):
            continue  # text layer: no OCR, nothing to compare
        gold = json.loads((ROOT / entry["gold"]).read_text())
        docs.append(
            {
                "group": "bench:" + ("scan" if "scan" in entry["id"] else "photo"),
                "id": entry["id"],
                "data": (ROOT / entry["path"]).read_bytes(),
                "fields": gold["fields"],
                "items": [i["amount"] for i in gold["line_items"]],
            }
        )
    return docs


def run_one(doc: dict, engine, settings) -> dict:
    started = time.perf_counter()
    result = process_bytes(doc["data"], settings=settings, engine=engine)
    out = result.to_dict()
    outcomes = [
        score_field(n, out["fields"][n]["value"], doc["fields"].get(n))
        for n in FIELD_TYPES
        if n in doc["fields"]
    ]
    want = Counter(doc["items"])
    got = Counter(i["amount"] for i in out["line_items"] if i["amount"] is not None)
    exact = got == want and len(out["line_items"]) == len(doc["items"])
    return {
        "group": doc["group"],
        "id": doc["id"],
        "right": sum(o.tp for o in outcomes),
        "wrong": sum(o.wrong for o in outcomes),
        "missed": sum(o.fn and not o.fp for o in outcomes),
        "items_exact": exact,
        "rows_right": sum((want & got).values()),
        "rows_true": sum(want.values()),
        "verified": out["line_items_status"] == "verified",
        "verified_wrong": out["line_items_status"] == "verified" and not exact,
        "action": out["decision"]["action"],
        "silent": out["decision"]["action"] == "accept" and any(o.wrong for o in outcomes),
        "seconds": time.perf_counter() - started,
    }


def summarize(rows: list[dict]) -> dict:
    return {
        "documents": len(rows),
        "fields_right": sum(r["right"] for r in rows),
        "fields_wrong": sum(r["wrong"] for r in rows),
        "fields_missed": sum(r["missed"] for r in rows),
        "rows_right": f"{sum(r['rows_right'] for r in rows)}/{sum(r['rows_true'] for r in rows)}",
        "items_exact": sum(r["items_exact"] for r in rows),
        "items_verified": sum(r["verified"] for r in rows),
        "ITEMS_VERIFIED_BUT_WRONG": sum(r["verified_wrong"] for r in rows),
        "decisions": dict(Counter(r["action"] for r in rows)),
        "ACCEPTED_WITH_WRONG_FIELD": sum(r["silent"] for r in rows),
        "seconds_mean": round(sum(r["seconds"] for r in rows) / len(rows), 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    docs = documents()
    print(f"{len(docs)} documents", flush=True)
    report = {}
    with TesseractEngine.autodetect(persistent=True, threads=2) as engine:
        for policy in (False, True):
            views.ADD_OTSU_VIEWS = policy
            started = time.perf_counter()
            with ThreadPoolExecutor(args.workers) as pool:
                rows = list(pool.map(lambda d: run_one(d, engine, e18.SETTINGS), docs))
            name = "on" if policy else "off"
            groups = defaultdict(list)
            for r in rows:
                groups[r["group"]].append(r)
                groups["ALL"].append(r)
            report[name] = {g: summarize(rs) for g, rs in sorted(groups.items())}
            report[name + "_rows"] = rows
            print(f"policy {name}: {time.perf_counter() - started:.0f}s", flush=True)
            for g, s in report[name].items():
                print(f"  {g:22s} {json.dumps(s)}", flush=True)
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
