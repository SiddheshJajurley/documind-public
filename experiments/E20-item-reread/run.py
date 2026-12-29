"""E20: re-reading the amount column of photos whose line items did not verify.

    python experiments/E20-item-reread/run.py [--workers 3]

The 64 receipt photos of E18/E19 (8 scenarios x 8). Each photo is read once; its extraction is
scored **without** and **with** re-reading (pipeline.reread_items) on the same OCR, so the
comparison is exact. Default settings (line items required, ADR-0025).

Per photo: decision, wrong header fields, line-item status and exactness (as E19), the
re-read outcome, every re-read value that was used and whether it is a true item amount, and
the time re-reading took.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from documind.extraction.extract import extract_fields
from documind.extraction.tokens import tokens_from_consensus
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.photo import PHOTO_DPI, read_photo
from documind.pipeline.reread_items import reread_items
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).parent
e18 = _load("e18", HERE.parent / "E18-field-extraction" / "run.py")
e19 = _load("e19", HERE.parent / "E19-line-items" / "run.py")
OUT = HERE / "output"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    engine = TesseractEngine.autodetect(persistent=True, threads=2)
    if engine is None:
        raise SystemExit("no Tesseract found")

    def one(scenario: PhotoConditions, seed: int) -> tuple[str, dict]:
        rng = random.Random(seed)
        conditions = PhotoConditions(
            **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
            | {
                "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
                "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
            }
        )
        receipt = make_receipt(seed)
        gray, _ = read_pdf_page(receipt.pdf, 0, 300)
        result = read_photo(photograph(gray, conditions, seed=seed).image, engine)
        h, w = result.rectified.image.shape
        tokens = tokens_from_consensus(result.page.words)
        before = extract_fields(tokens, w, h, e18.SETTINGS, result.readability)
        started = time.perf_counter()
        after = reread_items(
            result.rectified.image,
            tokens,
            before,
            engine,
            PHOTO_DPI,
            e18.SETTINGS,
            result.readability,
        )
        seconds = time.perf_counter() - started
        truth = e18.truth_of_receipt(seed)
        true_amounts = Counter(i.amount for i in receipt.items)
        used = (
            [r.used for r in after.item_reread.rows if r.used is not None]
            if (after.item_reread)
            else []
        )
        return scenario.name, {
            "seed": seed,
            "before": e19.one_row(before, truth, receipt.items),
            "after": e19.one_row(after, truth, receipt.items),
            "outcome": after.item_reread.outcome if after.item_reread else "not_run",
            "used": [str(v) for v in used],
            "used_wrong": sum(v not in true_amounts for v in used),
            "reread_seconds": round(seconds, 2) if after.item_reread else 0.0,
        }

    rows: dict[str, list[dict]] = defaultdict(list)
    started = time.perf_counter()
    with engine, ThreadPoolExecutor(args.workers) as pool:
        futures = [
            pool.submit(one, s, seed) for s in e18.PHOTO_SCENARIOS for seed in range(300, 308)
        ]
        for done, future in enumerate(as_completed(futures), start=1):
            name, row = future.result()
            rows[name].append(row)
            print(
                f"[{done:2d}/{len(futures)} {time.perf_counter() - started:5.0f}s] {name:16s}"
                f" {row['before']['action']:12s} -> {row['after']['action']:12s}"
                f" {row['outcome']:20s} used={row['used']} wrong={row['used_wrong']}",
                flush=True,
            )

    report = {}
    everything = [r for scenario in e18.PHOTO_SCENARIOS for r in rows[scenario.name]]
    for name, group in [(s.name, rows[s.name]) for s in e18.PHOTO_SCENARIOS] + [
        ("ALL", everything)
    ]:
        ran = [r for r in group if r["outcome"] != "not_run"]
        report[name] = {
            "before": e19.summarize([r["before"] for r in group]),
            "after": e19.summarize([r["after"] for r in group]),
            "reread_outcomes": dict(Counter(r["outcome"] for r in group)),
            "values_used": sum(len(r["used"]) for r in group),
            "values_used_wrong": sum(r["used_wrong"] for r in group),
            "reread_seconds_mean": round(sum(r["reread_seconds"] for r in ran) / len(ran), 2)
            if ran
            else None,
        }
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    print()
    for name, s in report.items():
        b, a = s["before"], s["after"]
        print(
            f"{name:15s} accept {b['decisions'].get('accept', 0):2d} -> "
            f"{a['decisions'].get('accept', 0):2d}"
            f"  verified {b['items_status'].get('verified', 0):2d}"
            f" -> {a['items_status'].get('verified', 0):2d}  silent {a['SILENT_FIELD_ERRORS']}"
            f"/{a['ITEMS_VERIFIED_BUT_WRONG']}  used {s['values_used']} (wrong"
            f" {s['values_used_wrong']})  outcomes {s['reread_outcomes']}"
            f"  {s['reread_seconds_mean']} s",
            flush=True,
        )


if __name__ == "__main__":
    main()
