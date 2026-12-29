"""E23: quantities printed on the item's own line ("Bananas  2 x 1.20  2.40") on photos.

    python experiments/E23-inline-quantities/run.py

The second receipt layout (`make_receipt(seed, inline_quantities=True)`): the same items as
the first layout, with each quantity on its item's line. 8 photo scenarios x 8 receipts (as
E18-E20). Each photo is read once; the extraction (and the amount re-read) then runs with the
inline-quantity rule off and on (`extraction.line_items.INLINE_QUANTITY`), so the comparison is
exact. The first layout's 64 cached E19 photos are re-scored the same way, to show they do not
get worse.

Per document: item rows right, quantities right, every row exact, items verified, verified but
wrong, and the decision.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from documind.domain.geometry import BBox
from documind.extraction import line_items
from documind.extraction.extract import extract_fields
from documind.extraction.tokens import Token, tokens_from_consensus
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


def score(x, truth) -> dict:
    want = Counter(i.amount for i in truth)
    got = Counter(i.amount for i in x.line_items if i.amount is not None)
    exact = got == want and len(x.line_items) == len(truth)
    qty_true = [i for i in truth if i.quantity > 1]
    by_amount = defaultdict(list)
    for row in x.line_items:
        by_amount[row.amount].append(row)
    qty_right = sum(
        any(r.quantity == i.quantity and r.unit_price == i.unit_price for r in by_amount[i.amount])
        for i in qty_true
    )
    return {
        "rows_right": sum((want & got).values()),
        "rows_true": len(truth),
        "qty_right": qty_right,
        "qty_true": len(qty_true),
        "exact": exact,
        "verified": x.line_items_status == "verified",
        "verified_wrong": x.line_items_status == "verified" and not exact,
        "action": x.decision.action,
    }


def run_photo(scenario: PhotoConditions, seed: int, engine) -> dict:
    rng = random.Random(seed)
    conditions = PhotoConditions(
        **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
        | {
            "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
            "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
        }
    )
    receipt = make_receipt(seed, inline_quantities=True)
    gray, _ = read_pdf_page(receipt.pdf, 0, 300)
    result = read_photo(photograph(gray, conditions, seed=seed).image, engine)
    h, w = result.rectified.image.shape
    tokens = tokens_from_consensus(result.page.words)
    row = {"scenario": scenario.name, "seed": seed}
    for policy in (False, True):
        line_items.INLINE_QUANTITY = policy
        x = extract_fields(tokens, w, h, e18.SETTINGS, result.readability)
        x = reread_items(
            result.rectified.image, tokens, x, engine, PHOTO_DPI, e18.SETTINGS, result.readability
        )
        row["on" if policy else "off"] = score(x, receipt.items)
    return row


def first_layout() -> dict:
    cache = HERE.parent / "E19-line-items" / "output" / "photo_tokens.json"
    rows = {"off": [], "on": []}
    for e in json.loads(cache.read_text()):
        tokens = [Token(f"t{i}", t, BBox(*b), a, m) for i, (t, b, a, m) in enumerate(e["tokens"])]
        truth = make_receipt(e["seed"]).items
        for policy in (False, True):
            line_items.INLINE_QUANTITY = policy
            x = extract_fields(tokens, *e["size"], e18.SETTINGS)
            rows["on" if policy else "off"].append(score(x, truth))
    return {k: summarize(v) for k, v in rows.items()}


def summarize(rows: list[dict]) -> dict:
    return {
        "documents": len(rows),
        "rows_right": f"{sum(r['rows_right'] for r in rows)}/{sum(r['rows_true'] for r in rows)}",
        "qty_right": f"{sum(r['qty_right'] for r in rows)}/{sum(r['qty_true'] for r in rows)}",
        "exact": sum(r["exact"] for r in rows),
        "verified": sum(r["verified"] for r in rows),
        "VERIFIED_BUT_WRONG": sum(r["verified_wrong"] for r in rows),
        "decisions": dict(Counter(r["action"] for r in rows)),
    }


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    OUT.mkdir(exist_ok=True)
    jobs = [(s, seed) for s in e18.PHOTO_SCENARIOS for seed in range(300, 308)]
    with TesseractEngine.autodetect(persistent=True, threads=2) as engine:
        # The policy switch is module-global: photos run in parallel, policies one after the
        # other inside each photo, so the flag never changes while a photo is being extracted.
        with ThreadPoolExecutor(1) as pool:
            rows = list(pool.map(lambda j: run_photo(*j, engine), jobs))
    line_items.INLINE_QUANTITY = True
    report = {"inline_layout": {}, "first_layout_cached": first_layout()}
    groups = defaultdict(list)
    for r in rows:
        groups[r["scenario"]].append(r)
        groups["ALL"].append(r)
    for name, group in groups.items():
        report["inline_layout"][name] = {p: summarize([r[p] for r in group]) for p in ("off", "on")}
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    for name, s in report["inline_layout"].items():
        print(f"{name:16s} off {json.dumps(s['off'])}\n{'':16s} on  {json.dumps(s['on'])}")
    print("first layout (cached E19 OCR):", json.dumps(report["first_layout_cached"], indent=1))


if __name__ == "__main__":
    main()
