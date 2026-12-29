"""E26: can a PDF's text layer be trusted? Design: docs/TEXT_LAYER_TRUST_DESIGN.md.

    python experiments/E26-text-layer-trust/run.py off   # the system without the check
    python experiments/E26-text-layer-trust/run.py on    # with the text-layer trust check

Documents (all synthetic invoices and receipts, none from bench-v0):
- hostile: the eight kinds of `documind.synth.hostile`, 10 invoices each (seeds 3000-3009);
- clean (false alarms): 40 invoices (seeds 3000-3039) and 20 receipts (seeds 3100-3119), as
  plain text-layer PDFs.
The gold is what a person sees on the page.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from documind.evaluation.fields import FIELD_TYPES, score_field
from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import LazyEngine, process_bytes
from documind.synth.hostile import HOSTILE_KINDS, make_hostile
from documind.synth.invoice import make_invoice
from documind.synth.receipt import make_receipt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bench = _load("make_bench_v0", ROOT / "scripts" / "make_bench_v0.py")


def documents() -> list[dict]:
    docs = []
    for kind in HOSTILE_KINDS:
        for seed in range(3000, 3010):
            h = make_hostile(seed, kind)
            docs.append({"group": kind, "id": f"{kind}-{seed}", "data": h.pdf, "gold": h.gold})
    for seed in range(3000, 3040):
        docs.append(
            {
                "group": "clean_invoice",
                "id": f"invoice-{seed}",
                "data": make_invoice(seed).pdf,
                "gold": bench.invoice_gold(seed)["fields"],
            }
        )
    for seed in range(3100, 3120):
        docs.append(
            {
                "group": "clean_receipt",
                "id": f"receipt-{seed}",
                "data": make_receipt(seed).pdf,
                "gold": bench.receipt_gold(seed)["fields"],
            }
        )
    return docs


def run_one(doc: dict, engine, check: bool) -> dict:
    started = time.perf_counter()
    result = process_bytes(doc["data"], SETTINGS, engine, verify_text_layer=check)
    out = result.to_dict()
    outcomes = {
        name: score_field(name, out["fields"][name]["value"], doc["gold"].get(name))
        for name in FIELD_TYPES
        if name in doc["gold"]
    }
    wrong = sorted(n for n, o in outcomes.items() if o.wrong or (o.fp and not o.tp))
    accepted = out["decision"]["action"] == "accept"
    return {
        "group": doc["group"],
        "id": doc["id"],
        "path": out["source"]["path"],
        "action": out["decision"]["action"],
        "reasons": out["decision"]["reasons"],
        "right": sum(o.tp for o in outcomes.values()),
        "wrong_fields": wrong,
        "missed": sum(o.fn and not o.fp for o in outcomes.values()),
        "accepted_wrong": accepted and bool(wrong),
        "check": out["source"].get("text_layer_check"),
        "seconds": round(time.perf_counter() - started, 2),
    }


def summarize(rows: list[dict]) -> dict:
    reasons = Counter(r for row in rows for r in row["reasons"])
    return {
        "documents": len(rows),
        "accepted": sum(r["action"] == "accept" for r in rows),
        "ACCEPTED_WITH_WRONG_FIELD": sum(r["accepted_wrong"] for r in rows),
        "docs_with_a_wrong_field": sum(bool(r["wrong_fields"]) for r in rows),
        "fields_right": sum(r["right"] for r in rows),
        "fields_wrong": sum(len(r["wrong_fields"]) for r in rows),
        "decisions": dict(Counter(r["action"] for r in rows)),
        "paths": dict(Counter(r["path"] for r in rows)),
        "top_reasons": dict(reasons.most_common(4)),
        "seconds_median": sorted(r["seconds"] for r in rows)[len(rows) // 2],
    }


def main() -> None:
    check = (sys.argv[1:] or ["on"])[0] == "on"
    docs = documents()
    engine = LazyEngine()
    try:
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda d: run_one(d, engine, check), docs))
    finally:
        engine.close()
    groups = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
        groups["ALL_HOSTILE" if r["group"] in HOSTILE_KINDS else "ALL_CLEAN"].append(r)
    report = {g: summarize(rs) for g, rs in groups.items()}
    OUT.mkdir(exist_ok=True)
    name = f"report_{'on' if check else 'off'}.json"
    (OUT / name).write_text(json.dumps({"summary": report, "rows": rows}, indent=1))
    print(f"check {'on' if check else 'off'}")
    for g in (*HOSTILE_KINDS, "ALL_HOSTILE", "clean_invoice", "clean_receipt", "ALL_CLEAN"):
        print(f"  {g:16s} {json.dumps(report[g])}")


if __name__ == "__main__":
    main()
