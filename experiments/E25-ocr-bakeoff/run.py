"""E25: OCR bake-off. Tesseract vs RapidOCR vs Tesseract with RapidOCR as a second voter.

    python experiments/E25-ocr-bakeoff/run.py [setup ...]   (default: all three)

Design: docs/SECOND_OCR_ENGINE_DESIGN.md. The same documents through the full pipeline
(flatten, OCR, extraction, decimal restoring, amount re-read) for each OCR setup:
- tesseract:        the current setup (planned Tesseract views + consensus);
- rapid:            RapidOCR alone, one reading per page (it also does the re-reads);
- tesseract+rapid:  the Tesseract views plus RapidOCR as one more voter.

Documents (no frozen test data):
- the 40 OCR'd bench-v0 dev documents (20 invoice scans, 20 receipt photos);
- 64 receipt photos: 8 scenarios x 8 receipts, seeds 300-303 in the first layout (quantity
  line below the item) and 304-307 in the second (quantity on the item's line).

Per document and setup: fields right / wrong / missed, item rows right, quantities right,
every row exact, items verified, verified but wrong, the decision, accepted with a wrong field,
and seconds.
"""

from __future__ import annotations

import importlib.util
import json
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import cv2

from documind.evaluation.fields import FIELD_TYPES, score_field
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import OCR_SETUPS, LazyEngine, process_bytes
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


def documents() -> list[dict]:
    docs = []
    for scenario in e18.PHOTO_SCENARIOS:
        for seed in range(300, 308):
            inline = seed >= 304
            receipt = make_receipt(seed, inline_quantities=inline)
            rng = random.Random(seed)
            conditions = PhotoConditions(
                **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
                | {
                    "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
                    "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
                }
            )
            gray, _ = read_pdf_page(receipt.pdf, 0, 300)
            ok, data = cv2.imencode(".jpg", photograph(gray, conditions, seed=seed).image)
            gold = {
                k: (str(v) if v is not None else None)
                for k, v in e18.truth_of_receipt(seed).items()
            }
            gold["supplier_name"] = receipt.key_values["supplier"]
            docs.append(
                {
                    "group": f"photo:{scenario.name}",
                    "layout": "inline" if inline else "below",
                    "id": f"{scenario.name}-{seed}",
                    "data": data.tobytes(),
                    "fields": gold,
                    "items": [
                        (f"{i.amount:.2f}", i.quantity, f"{i.unit_price:.2f}")
                        for i in receipt.items
                    ],
                }
            )
    manifest = ROOT / "eval" / "manifests" / "bench-v0-dev.jsonl"
    for line in manifest.read_text().splitlines():
        entry = json.loads(line)
        if entry["id"].startswith("inv-pdf"):
            continue
        gold = json.loads((ROOT / entry["gold"]).read_text())
        docs.append(
            {
                "group": "bench:" + ("scan" if "scan" in entry["id"] else "photo"),
                "layout": "bench",
                "id": entry["id"],
                "data": (ROOT / entry["path"]).read_bytes(),
                "fields": gold["fields"],
                "items": [
                    (i["amount"], i["quantity"], i["unit_price"]) for i in gold["line_items"]
                ],
            }
        )
    return docs


def run_one(doc: dict, engine) -> dict:
    started = time.perf_counter()
    result = process_bytes(doc["data"], settings=e18.SETTINGS, engine=engine)
    out = result.to_dict()
    outcomes = [
        score_field(n, out["fields"][n]["value"], doc["fields"].get(n))
        for n in FIELD_TYPES
        if n in doc["fields"]
    ]
    want = Counter(a for a, _, _ in doc["items"])
    rows = out["line_items"]
    got = Counter(i["amount"] for i in rows if i["amount"] is not None)
    exact = got == want and len(rows) == len(doc["items"])
    by_amount = defaultdict(list)
    for r in rows:
        by_amount[r["amount"]].append(r)
    qty_true = [(a, q, u) for a, q, u in doc["items"] if q > 1]
    qty_right = sum(
        any(
            r["quantity"] is not None
            and Decimal(r["quantity"]) == q
            and r["unit_price"] is not None
            and Decimal(r["unit_price"]) == Decimal(u)
            for r in by_amount[a]
        )
        for a, q, u in qty_true
    )
    return {
        "group": doc["group"],
        "layout": doc["layout"],
        "id": doc["id"],
        "right": sum(o.tp for o in outcomes),
        "wrong": sum(o.wrong for o in outcomes),
        "missed": sum(o.fn and not o.fp for o in outcomes),
        "rows_right": sum((want & got).values()),
        "rows_true": sum(want.values()),
        "qty_right": qty_right,
        "qty_true": len(qty_true),
        "exact": exact,
        "verified": out["line_items_status"] == "verified",
        "verified_wrong": out["line_items_status"] == "verified" and not exact,
        "action": out["decision"]["action"],
        "silent": out["decision"]["action"] == "accept" and any(o.wrong for o in outcomes),
        "seconds": time.perf_counter() - started,
    }


def summarize(rows: list[dict]) -> dict:
    right, wrong, missed = (sum(r[k] for r in rows) for k in ("right", "wrong", "missed"))
    precision = right / (right + wrong) if right + wrong else None
    recall = right / (right + missed + wrong) if right + missed + wrong else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {
        "documents": len(rows),
        "field_micro_f1": round(f1, 4) if f1 else None,
        "fields_right_wrong_missed": [right, wrong, missed],
        "rows_right": f"{sum(r['rows_right'] for r in rows)}/{sum(r['rows_true'] for r in rows)}",
        "qty_right": f"{sum(r['qty_right'] for r in rows)}/{sum(r['qty_true'] for r in rows)}",
        "items_exact": sum(r["exact"] for r in rows),
        "items_verified": sum(r["verified"] for r in rows),
        "ITEMS_VERIFIED_BUT_WRONG": sum(r["verified_wrong"] for r in rows),
        "ACCEPTED_WITH_WRONG_FIELD": sum(r["silent"] for r in rows),
        "decisions": dict(Counter(r["action"] for r in rows)),
        "seconds_mean": round(sum(r["seconds"] for r in rows) / len(rows), 1),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    docs = documents()
    print(f"{len(docs)} documents", flush=True)
    report: dict = {}
    import sys

    chosen = sys.argv[1:] or list(OCR_SETUPS)  # e.g. "rapid tesseract+rapid"
    for setup in chosen:
        engine = LazyEngine(setup)
        started = time.perf_counter()
        try:
            with ThreadPoolExecutor(3) as pool:
                rows = list(pool.map(lambda d, e=engine: run_one(d, e), docs))
        finally:
            engine.close()
        groups = defaultdict(list)
        for r in rows:
            groups[r["group"]].append(r)
            groups[f"layout:{r['layout']}"].append(r)
            groups["ALL"].append(r)
        report[setup] = {g: summarize(rs) for g, rs in sorted(groups.items())}
        report[setup + "_rows"] = rows
        print(f"\n{setup}: {time.perf_counter() - started:.0f}s", flush=True)
        for g in ("ALL", "bench:scan", "bench:photo", "layout:below", "layout:inline"):
            print(f"  {g:14s} {json.dumps(report[setup][g])}", flush=True)
    name = "report.json" if len(chosen) == len(OCR_SETUPS) else f"report_{'_'.join(chosen)}.json"
    (OUT / name).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
