"""E22: at what blur does reading collapse, and can the sharpness measure tell in advance?

    python experiments/E22-blur-sweep/run.py

The same 8 receipts (seeds 300-307), photographed as in scenario A_clear (1700 px) with
Gaussian blur sigma 0, 1.0, 1.5, 2.0, 2.5, 3.0 and 3.5. Each photo goes through the full
pipeline (flatten, multi-view OCR, extraction, amount re-read). Recorded per photo:
- the flattened page's measured relative sharpness (sharpness / contrast^2: blur only, not
  fading) and text height;
- the verdict before extraction, and the final decision;
- fields right / wrong / missed, item rows right, items verified, verified but wrong.

The question for the retake threshold: is there a relative-sharpness value below which the
reading is useless (rows right under half, or required fields missing), with no usable photo
below it? Then those photos can be told "too blurry, retake" before a person wastes time.
"""

from __future__ import annotations

import importlib.util
import json
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from documind.evaluation.fields import FIELD_TYPES, score_field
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
OUT = HERE / "output"
SIGMAS = (0.0, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5)
SEEDS = range(300, 308)


def one(sigma: float, seed: int, engine) -> dict:
    rng = random.Random(seed)
    conditions = PhotoConditions(
        f"blur_{sigma}",
        1700,
        blur_sigma=sigma,
        tilt_deg=rng.uniform(-8, 8),
        perspective=rng.uniform(0.03, 0.10),
    )
    receipt = make_receipt(seed)
    gray, _ = read_pdf_page(receipt.pdf, 0, 300)
    started = time.perf_counter()
    result = read_photo(photograph(gray, conditions, seed=seed).image, engine)
    h, w = result.rectified.image.shape
    tokens = tokens_from_consensus(result.page.words)
    x = extract_fields(tokens, w, h, e18.SETTINGS, result.readability)
    x = reread_items(
        result.rectified.image, tokens, x, engine, PHOTO_DPI, e18.SETTINGS, result.readability
    )
    truth = e18.truth_of_receipt(seed)
    outcomes = [score_field(n, x.fields[n].value, truth.get(n)) for n in FIELD_TYPES if n in truth]
    want = Counter(i.amount for i in receipt.items)
    got = Counter(i.amount for i in x.line_items if i.amount is not None)
    exact = got == want and len(x.line_items) == len(receipt.items)
    q = result.page.quality
    return {
        "sigma": sigma,
        "seed": seed,
        "relative_sharpness": q.relative_sharpness,
        "sharpness": q.sharpness,
        "contrast": q.contrast,
        "text_height_px": q.text_height_px,
        "verdict": result.readability.action.value,
        "verdict_reasons": list(result.readability.reasons),
        "decision": x.decision.action,
        "fields_right": sum(o.tp for o in outcomes),
        "fields_wrong": sum(o.wrong for o in outcomes),
        "fields_missed": sum(o.fn and not o.fp for o in outcomes),
        "rows_right": sum((want & got).values()),
        "rows_true": len(receipt.items),
        "items_verified": x.line_items_status == "verified",
        "verified_wrong": x.line_items_status == "verified" and not exact,
        "silent": x.decision.action == "accept" and any(o.wrong for o in outcomes),
        "seconds": round(time.perf_counter() - started, 1),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    jobs = [(s, seed) for s in SIGMAS for seed in SEEDS]
    with TesseractEngine.autodetect(persistent=True, threads=2) as engine:
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda j: one(*j, engine), jobs))
    (OUT / "report.json").write_text(json.dumps(rows, indent=1))
    print(
        "sigma  rel.sharpness(min-max)  rows right  fields right/wrong/missed  verified  verdicts"
    )
    for sigma in SIGMAS:
        g = [r for r in rows if r["sigma"] == sigma]
        rs = [r["relative_sharpness"] for r in g]
        print(
            f"{sigma:4.1f}   {min(rs):.4f}-{max(rs):.4f}   "
            f"{sum(r['rows_right'] for r in g):3d}/{sum(r['rows_true'] for r in g):3d}   "
            f"{sum(r['fields_right'] for r in g)}/{sum(r['fields_wrong'] for r in g)}/"
            f"{sum(r['fields_missed'] for r in g)}   {sum(r['items_verified'] for r in g)}/8   "
            f"{dict(Counter(r['verdict'] for r in g))}  silent {sum(r['silent'] for r in g)}"
            f" verified-wrong {sum(r['verified_wrong'] for r in g)}"
        )
    print("\nper photo, sorted by relative sharpness (rows right share, required fields):")
    for r in sorted(rows, key=lambda r: r["relative_sharpness"]):
        share = r["rows_right"] / r["rows_true"]
        print(
            f"  {r['relative_sharpness']:.4f}  sigma {r['sigma']}  seed {r['seed']}  rows "
            f"{share:.2f}  fields {r['fields_right']}/{r['fields_wrong']}/{r['fields_missed']}"
            f"  verdict {r['verdict']} -> {r['decision']}"
        )


if __name__ == "__main__":
    main()
