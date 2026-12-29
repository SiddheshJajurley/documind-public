"""E06: does a small local LLM help, and is it safe? (Stage 3.4, docs/PHASE3_DESIGN.md)

    python experiments/E06-llm/run.py --model Qwen3.5-2B-Q4_K_M --threads 8 --modes off,fill,check

Starts a llama.cpp server container for the model (var/models/, ghcr.io/ggml-org/llama.cpp:server),
then runs the same documents through extraction with `llm_mode` off / fill / check:
- **unseen:** 20 invoices in a layout the rules have never seen (`synth.invoice_unseen`, seeds
  5000-5019), text layer;
- **ocr:** the 40 OCR'd bench-v0 dev documents (20 damaged scans, 20 receipt photos), replayed from
  the default OCR setup's cached words (var/calibration/<setup>/bench_dev.json), so every mode and
  model sees exactly the same OCR text.
Scored against the gold: fields right / wrong / missed, accepted, accepted with a wrong field,
LLM seconds per call. Adoption (docs/PHASE3_DESIGN.md): recall on unseen rises, and accepted-wrong
stays 0.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import time
import urllib.request
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from documind.domain.geometry import BBox
from documind.evaluation.fields import FIELD_TYPES, score_field
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token, tokens_from_text_layer
from documind.ocr.readability import Action, ReadabilityReport
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import ocr_setup_id
from documind.synth.invoice_unseen import make_unseen_invoice

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"
IMAGE = "ghcr.io/ggml-org/llama.cpp:server"
PORT = 8090
CONTAINER = "documind-llm-e06"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def start_server(model: str, threads: int) -> None:
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    subprocess.run(
        [
            "docker", "run", "-d", "--name", CONTAINER, "-p", f"127.0.0.1:{PORT}:8080",
            "-v", f"{ROOT / 'var' / 'models'}:/models:ro", IMAGE,
            "-m", f"/models/{model}.gguf", "-c", "4096", "-t", str(threads), "--parallel", "1",
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    deadline = time.time() + 180
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return
        except Exception:  # noqa: BLE001 - not up yet
            pass
        time.sleep(2)
    raise RuntimeError("the llama.cpp server did not start")


def stop_server() -> None:
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


def documents() -> list[dict]:
    docs = []
    for seed in range(5000, 5020):
        u = make_unseen_invoice(seed)
        gray, words = read_pdf_page(u.pdf, 0, 200)
        h, w = gray.shape
        docs.append(
            {
                "set": "unseen",
                "id": f"unseen-{seed}",
                "tokens": tokens_from_text_layer(words, w, h),
                "size": (w, h),
                "readability": None,
                "gold": u.gold,
            }
        )
    manifest = [
        json.loads(x) for x in (ROOT / "eval/manifests/bench-v0-dev.jsonl").read_text().splitlines()
    ]
    cache = json.loads((ROOT / "var/calibration" / ocr_setup_id() / "bench_dev.json").read_text())
    for entry, out in zip(manifest, cache, strict=True):
        if out["source"]["path"] == "text_layer":
            continue
        r = out["readability"]
        readability = ReadabilityReport(
            Action(r["action"]), tuple(r["reasons"]), r["text_height_px"], 0, 0, ()
        )
        tokens = [
            Token(
                f"t{i}",
                wd["text"],
                BBox(*(wd["bbox"][k] * 1000 for k in ("x0", "y0", "x1", "y1"))),
                wd["ocr_agreement"],
                wd["read_by"],
            )
            for i, wd in enumerate(out["words"])
        ]
        gold = json.loads((ROOT / entry["gold"]).read_text())["fields"]
        docs.append(
            {
                "set": "ocr",
                "id": entry["id"],
                "tokens": tokens,
                "size": (1000.0, 1000.0),
                "readability": readability,
                "gold": gold,
            }
        )
    return docs


def run_mode(docs: list[dict], mode: str) -> list[dict]:
    settings = replace(SETTINGS, llm_mode=mode)
    rows = []
    for doc in docs:
        x = extract_fields(doc["tokens"], *doc["size"], settings, doc["readability"])
        outcomes = {
            n: score_field(n, None if x.fields[n].value is None else str(x.fields[n].value), g)
            for n, g in doc["gold"].items()
            if n in FIELD_TYPES
        }
        wrong = sorted(n for n, o in outcomes.items() if o.wrong or (o.fp and not o.tp))
        rows.append(
            {
                "set": doc["set"],
                "id": doc["id"],
                "right": sum(o.tp for o in outcomes.values()),
                "wrong": wrong,
                "missed": sum(o.fn and not o.fp for o in outcomes.values()),
                "action": x.decision.action,
                "accepted_wrong": x.decision.action == "accept" and bool(wrong),
                "llm": x.llm,
            }
        )
        if x.llm:
            print(f"  {mode} {doc['id']}: {x.llm.get('used')} {x.llm.get('seconds')}s", flush=True)
    return rows


def summarize(rows: list[dict]) -> dict:
    calls = [r["llm"] for r in rows if r["llm"] and "seconds" in r["llm"]]
    errors = [r["llm"]["error"] for r in rows if r["llm"] and "error" in r["llm"]]
    right = sum(r["right"] for r in rows)
    wrong = sum(len(r["wrong"]) for r in rows)
    missed = sum(r["missed"] for r in rows)
    return {
        "documents": len(rows),
        "fields_right_wrong_missed": [right, wrong, missed],
        "recall": round(right / (right + wrong + missed), 4) if right + wrong + missed else None,
        "accepted": sum(r["action"] == "accept" for r in rows),
        "ACCEPTED_WITH_WRONG_FIELD": sum(r["accepted_wrong"] for r in rows),
        "llm_calls": len(calls),
        "llm_errors": len(errors),
        "llm_seconds_median": sorted(c["seconds"] for c in calls)[len(calls) // 2]
        if calls
        else None,
        "llm_fields_filled": sum(v == "filled" for c in calls for v in c.get("used", {}).values()),
        "llm_not_on_page": sum(
            v == "not_on_the_page" for c in calls for v in c.get("used", {}).values()
        ),
        "llm_disagrees": sum(v == "disagrees" for c in calls for v in c.get("used", {}).values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="Qwen3.5-2B-Q4_K_M")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--modes", default="off,fill,check")
    parser.add_argument("--sets", default="unseen,ocr")
    args = parser.parse_args()
    import os

    os.environ["DOCUMIND_LLM_URL"] = f"http://127.0.0.1:{PORT}"
    docs = [d for d in documents() if d["set"] in args.sets.split(",")]
    modes = args.modes.split(",")
    report: dict = {"model": args.model, "threads": args.threads}
    if any(m != "off" for m in modes):
        start_server(args.model, args.threads)
    try:
        for mode in modes:
            rows = run_mode(docs, mode)
            groups = defaultdict(list)
            for r in rows:
                groups[r["set"]].append(r)
            report[mode] = {s: summarize(rs) for s, rs in groups.items()}
            report[f"{mode}_rows"] = rows
            print(mode, json.dumps(report[mode]), flush=True)
    finally:
        stop_server()
    OUT.mkdir(exist_ok=True)
    (OUT / f"report_{args.model}_{'-'.join(modes)}.json").write_text(
        json.dumps(report, indent=1, default=str)
    )


if __name__ == "__main__":
    main()
