"""E18: field extraction (total, subtotal, tax, date, document number) on real OCR output.

    python experiments/E18-field-extraction/run.py [--workers 4] [--skip-photos]

Part 1, invoices: the 60 degraded invoices of E15, from E15's cached OCR. Consensus over all
cached views (no new OCR), then extraction. Run E15 first.
Part 2, receipt photos: 8 E16 scenarios x 8 photos, through the full photo pipeline plus
extraction.

Per field, every outcome is one of:
- right: extracted/inferred and equal to the truth;
- abstained: missing or conflict, so no value claimed;
- wrong: a value claimed that differs from the truth. This is the dangerous one.

**The safety metric:** documents *accepted* with any wrong field. It must be 0.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path

from documind.domain.geometry import BBox
from documind.extraction.extract import Extraction, ExtractionSettings, extract_fields
from documind.extraction.tokens import tokens_from_consensus
from documind.ocr.base import OcrWord
from documind.ocr.consensus import ViewReading, build_consensus
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.extract import extract_from_photo
from documind.synth.degrade import Degradation, degrade
from documind.synth.invoice import make_invoice
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
FIELDS = ("total", "subtotal", "tax", "date", "document_number")
E15_CACHE = Path(__file__).parents[1] / "E15-multiview-consensus" / "output" / "ocr.json"
E15_CONDITIONS = (
    Degradation("clean"),
    Degradation("blur_1.2", blur_sigma=1.2),
    Degradation("blur_2.0", blur_sigma=2.0),
    Degradation("lowres_100dpi", scale=0.5),
    Degradation("noise_jpeg", noise_sigma=20.0, jpeg_quality=35),
    Degradation("phone_like", blur_sigma=1.5, scale=0.6, noise_sigma=10.0, jpeg_quality=50),
)
E15_VIEWS = ("base", "sparse", "up2", "up2_sharp", "up2_sparse", "clahe_bin", "denoise")
PHOTO_SCENARIOS = (
    PhotoConditions("A_clear", 1700),
    PhotoConditions("B_far_900px", 900),
    PhotoConditions("B_far_650px", 650),
    PhotoConditions("C_blurry", 1650, blur_sigma=2.0),
    PhotoConditions("C_faded_shadow", 1650, fade=0.55, shading=0.45),
    PhotoConditions("C_folded", 1650, folds=2, shading=0.2),
    PhotoConditions("D_upside_down", 1650, tilt_deg=180),
    PhotoConditions("E_two_receipts", 1500, second_receipt=True),
)
OUT = Path(__file__).parent / "output"


def truth_of_invoice(seed: int) -> dict[str, object]:
    kv = make_invoice(seed).key_values
    return {
        "total": Decimal(kv["total"].replace(",", "")),
        "subtotal": Decimal(kv["subtotal"].replace(",", "")),
        "tax": Decimal(kv["tax"].replace(",", "")),
        "date": dt.datetime.strptime(kv["invoice_date"], "%d/%m/%Y").date(),
        "document_number": kv["invoice_number"],
    }


def truth_of_receipt(seed: int, n_items: int | None = None) -> dict[str, object]:
    kv = make_receipt(seed, n_items=n_items).key_values
    return {
        "total": Decimal(kv["total"].replace(",", "")),
        "subtotal": Decimal(kv["subtotal"].replace(",", "")),
        "tax": Decimal(kv["tax"].replace(",", "")),
        "date": dt.datetime.strptime(kv["date"], "%d/%m/%Y").date(),
        "document_number": kv["receipt_no"],
    }


def score(x: Extraction, truth: dict[str, object]) -> dict:
    outcomes = {}
    for name in FIELDS:
        f = x.fields[name]
        if f.value is None:
            outcomes[name] = "abstained"
        else:
            outcomes[name] = "right" if f.value == truth[name] else "wrong"
    wrong = [n for n, o in outcomes.items() if o == "wrong"]
    return {
        "outcomes": outcomes,
        "action": x.decision.action,
        "reasons": list(x.decision.reasons),
        "wrong_fields": wrong,
        "silent_error": x.decision.action == "accept" and bool(wrong),
        "wrong_values": {n: [str(x.fields[n].value), str(truth[n])] for n in wrong},
    }


def summarize(rows: list[dict]) -> dict:
    per_field = {n: Counter(r["outcomes"][n] for r in rows) for n in FIELDS}
    accepted = [r for r in rows if r["action"] == "accept"]
    return {
        "documents": len(rows),
        "fields_right": {n: f"{c['right']}/{len(rows)}" for n, c in per_field.items()},
        "fields_wrong": {n: c["wrong"] for n, c in per_field.items()},
        "fields_abstained": {n: c["abstained"] for n, c in per_field.items()},
        "decisions": dict(Counter(r["action"] for r in rows)),
        "accepted_all_right": sum(not r["wrong_fields"] for r in accepted),
        "SILENT_ERRORS": sum(r["silent_error"] for r in rows),
        "top_review_reasons": dict(Counter(x for r in rows for x in r["reasons"]).most_common(8)),
        "wrong_examples": [r["wrong_values"] for r in rows if r["wrong_fields"]][:6],
    }


def part_invoices() -> dict:
    cache = json.loads(E15_CACHE.read_text())
    report = {}
    for condition in E15_CONDITIONS:
        rows = []
        for seed in range(100, 110):
            gray, _ = read_pdf_page(make_invoice(seed).pdf, 0, 200)
            gray = degrade(gray, condition, seed=seed)
            h, w = gray.shape
            readings = []
            for view in E15_VIEWS:
                words = tuple(
                    OcrWord(t, c, BBox(x0, y0, x1, y1), line)
                    for t, c, x0, y0, x1, y1, line in cache["words"][
                        f"{condition.name}|{view}|{seed}"
                    ]
                )
                readings.append(ViewReading(view, words))
            consensus = build_consensus(readings)
            x = extract_fields(tokens_from_consensus(consensus.words), w, h, SETTINGS)
            rows.append(score(x, truth_of_invoice(seed)))
        report[condition.name] = summarize(rows)
        s = report[condition.name]
        print(
            f"invoices {condition.name:14s} right {s['fields_right']}  wrong {s['fields_wrong']}"
            f"  decisions {s['decisions']}  SILENT {s['SILENT_ERRORS']}",
            flush=True,
        )
    return report


def part_photos(workers: int) -> dict:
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
        gray, _ = read_pdf_page(make_receipt(seed).pdf, 0, 300)
        photo = photograph(gray, conditions, seed=seed)
        result, x = extract_from_photo(photo.image, engine, SETTINGS)
        row = score(x, truth_of_receipt(seed))
        row["page_level_verdict"] = result.readability.action.value
        return scenario.name, row

    rows: dict[str, list[dict]] = defaultdict(list)
    started = time.perf_counter()
    with engine, ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(one, s, seed) for s in PHOTO_SCENARIOS for seed in range(300, 308)]
        for done, future in enumerate(as_completed(futures), start=1):
            name, row = future.result()
            rows[name].append(row)
            print(
                f"[{done:2d}/{len(futures)} {time.perf_counter() - started:5.0f}s] {name:16s} "
                f"{row['action']:12s} wrong={row['wrong_fields']}",
                flush=True,
            )
    report = {}
    for scenario in PHOTO_SCENARIOS:
        s = summarize(rows[scenario.name])
        s["page_level_verdicts"] = dict(
            Counter(r["page_level_verdict"] for r in rows[scenario.name])
        )
        report[scenario.name] = s
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--skip-photos", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    report = {"invoices": part_invoices() if E15_CACHE.exists() else "E15 cache missing"}
    if not args.skip_photos:
        report["photos"] = part_photos(args.workers)
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    print("\nwritten", OUT / "report.json")


if __name__ == "__main__":
    main()
