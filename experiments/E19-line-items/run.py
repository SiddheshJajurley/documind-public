"""E19: line-item extraction, scored against the generators' true items.

    python experiments/E19-line-items/run.py [--label baseline] [--workers 4]

Same documents as E18: the 60 degraded invoices (E15's cached OCR) and 8 receipt-photo
scenarios x 8 photos. The photo OCR is slow (about 3 minutes), so its tokens and readability
verdicts are cached in output/photo_tokens.json on the first run; later runs re-run only the
extraction, in seconds. Delete the cache to re-read the photos.

Per document:
- row recall: true items whose amount was extracted on some row (as a multiset);
- row precision: extracted rows whose amount is a true item amount;
- R-ARITH-001: pass / fail / unable_to_evaluate;
- the decision, and the E18 safety metric (accepted with a wrong header field);
- line items **claimed verified but wrong**: the line-item safety metric. Must be 0.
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

from documind.domain.geometry import BBox
from documind.extraction.extract import Extraction, extract_fields
from documind.extraction.tokens import Token, tokens_from_consensus
from documind.ocr.base import OcrWord
from documind.ocr.consensus import ViewReading, build_consensus
from documind.ocr.readability import Action, ReadabilityReport
from documind.pdf.text_layer import read_pdf_page
from documind.synth.degrade import degrade
from documind.synth.invoice import make_invoice
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt

_spec = importlib.util.spec_from_file_location(
    "e18", Path(__file__).parents[1] / "E18-field-extraction" / "run.py"
)
e18 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(e18)

OUT = Path(__file__).parent / "output"
PHOTO_CACHE = OUT / "photo_tokens.json"


def score_items(x: Extraction, truth_items) -> dict:
    want = Counter(i.amount for i in truth_items)
    got = Counter(i.amount for i in x.line_items if i.amount is not None)
    matched = sum((want & got).values())
    r001 = next((r.outcome for r in x.validation if r.rule == "R-ARITH-001"), "absent")
    exact = got == want and len(x.line_items) == len(truth_items)
    status = getattr(x, "line_items_status", None)
    return {
        "true_rows": len(truth_items),
        "matched": matched,
        "extracted": sum(got.values()),
        "r001": r001,
        "exact": exact,
        "items_status": status,
        "items_silent": status == "verified" and not exact,
    }


def one_row(x: Extraction, truth, truth_items) -> dict:
    row = e18.score(x, truth)
    row |= score_items(x, truth_items)
    return row


def invoices() -> dict[str, list[dict]]:
    cache = json.loads(e18.E15_CACHE.read_text())
    rows = defaultdict(list)
    for condition in e18.E15_CONDITIONS:
        for seed in range(100, 110):
            invoice = make_invoice(seed)
            gray, _ = read_pdf_page(invoice.pdf, 0, 200)
            gray = degrade(gray, condition, seed=seed)
            h, w = gray.shape
            readings = [
                ViewReading(
                    view,
                    tuple(
                        OcrWord(t, c, BBox(x0, y0, x1, y1), line)
                        for t, c, x0, y0, x1, y1, line in cache["words"][
                            f"{condition.name}|{view}|{seed}"
                        ]
                    ),
                )
                for view in e18.E15_VIEWS
            ]
            tokens = tokens_from_consensus(build_consensus(readings).words)
            x = extract_fields(tokens, w, h, e18.SETTINGS)
            rows[condition.name].append(one_row(x, e18.truth_of_invoice(seed), invoice.items))
    return rows


def cache_photos(workers: int) -> None:
    from documind.ocr.tesseract import TesseractEngine
    from documind.pipeline.photo import read_photo

    engine = TesseractEngine.autodetect(persistent=True, threads=2)
    if engine is None:
        raise SystemExit("no Tesseract found")

    def one(scenario: PhotoConditions, seed: int) -> dict:
        rng = random.Random(seed)
        conditions = PhotoConditions(
            **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
            | {
                "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
                "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
            }
        )
        gray, _ = read_pdf_page(make_receipt(seed).pdf, 0, 300)
        result = read_photo(photograph(gray, conditions, seed=seed).image, engine)
        h, w = result.rectified.image.shape
        r = result.readability
        return {
            "scenario": scenario.name,
            "seed": seed,
            "size": [w, h],
            "tokens": [
                [t.text, [t.box.x0, t.box.y0, t.box.x1, t.box.y1], t.agreement, t.method]
                for t in tokens_from_consensus(result.page.words)
            ],
            "readability": [
                r.action.value,
                list(r.reasons),
                r.text_height_px,
                r.numeric_words,
                r.uncertain_numeric_words,
                list(r.uncertain_examples),
            ],
        }

    entries, started = [], time.perf_counter()
    with engine, ThreadPoolExecutor(workers) as pool:
        futures = [
            pool.submit(one, s, seed) for s in e18.PHOTO_SCENARIOS for seed in range(300, 308)
        ]
        for done, future in enumerate(as_completed(futures), start=1):
            entries.append(future.result())
            print(f"[{done:2d}/{len(futures)} {time.perf_counter() - started:5.0f}s]", flush=True)
    PHOTO_CACHE.write_text(json.dumps(entries))


def photos() -> dict[str, list[dict]]:
    rows = defaultdict(list)
    for e in json.loads(PHOTO_CACHE.read_text()):
        tokens = [
            Token(f"t{i}", text, BBox(*box), agreement, method)
            for i, (text, box, agreement, method) in enumerate(e["tokens"])
        ]
        action, reasons, height, numeric, uncertain, examples = e["readability"]
        readability = ReadabilityReport(
            Action(action), tuple(reasons), height, numeric, uncertain, tuple(examples)
        )
        x = extract_fields(tokens, *e["size"], e18.SETTINGS, readability)
        receipt = make_receipt(e["seed"])
        rows[e["scenario"]].append(one_row(x, e18.truth_of_receipt(e["seed"]), receipt.items))
    return rows


def summarize(rows: list[dict]) -> dict:
    true_rows = sum(r["true_rows"] for r in rows)
    extracted = sum(r["extracted"] for r in rows)
    matched = sum(r["matched"] for r in rows)
    return {
        "documents": len(rows),
        "row_recall": round(matched / true_rows, 3),
        "row_precision": round(matched / extracted, 3) if extracted else None,
        "all_rows_exact": sum(r["exact"] for r in rows),
        "r001": dict(Counter(r["r001"] for r in rows)),
        "decisions": dict(Counter(r["action"] for r in rows)),
        "items_status": dict(Counter(str(r["items_status"]) for r in rows)),
        "SILENT_FIELD_ERRORS": sum(r["silent_error"] for r in rows),
        "ITEMS_VERIFIED_BUT_WRONG": sum(r["items_silent"] for r in rows),
        "top_review_reasons": dict(Counter(x for r in rows for x in r["reasons"]).most_common(5)),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="run")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--skip-photos", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    parts = [("invoices", invoices())]
    if not args.skip_photos:
        if not PHOTO_CACHE.exists():
            cache_photos(args.workers)
        parts.append(("photos", photos()))
    report = {}
    for part, rows in parts:
        report[part] = {name: summarize(r) for name, r in rows.items()}
        everything = [x for r in rows.values() for x in r]
        report[part]["ALL"] = summarize(everything)
        for name, s in report[part].items():
            print(
                f"{part:8s} {name:15s} recall {s['row_recall']:.3f} prec {s['row_precision']}"
                f" exact {s['all_rows_exact']:2d}/{s['documents']} r001 {s['r001']}"
                f" decisions {s['decisions']} items {s['items_status']}"
                f" silent {s['SILENT_FIELD_ERRORS']}/{s['ITEMS_VERIFIED_BUT_WRONG']}",
                flush=True,
            )
    (OUT / f"report_{args.label}.json").write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
