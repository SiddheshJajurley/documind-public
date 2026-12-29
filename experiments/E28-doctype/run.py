"""E28: does the document-type router (Stage 3.5) tell invoices, receipts and look-alikes apart?
Design: docs/PHASE3_DESIGN.md.

    python experiments/E28-doctype/run.py

Three sets, each scored as a confusion matrix (gold kind x routed kind):
- **text layer:** bench-v0 dev's 20 text PDFs, 40 more invoices (seeds 3000-3039), 20 receipts
  as PDFs (3100-3119) and 36 look-alikes (6 kinds x 6 seeds, `synth.other_documents`). Words come
  straight from the text layer; no OCR.
- **OCR (cached):** the words read by the default OCR setup for the calibrator (60 damaged
  invoice scans, 64 receipt photos, the 40 OCR'd bench-v0 dev documents), from
  var/calibration/<setup>/ (build them with scripts/build_calibration.py).
- **OCR'd look-alikes:** 12 look-alikes (6 kinds x 2) as image-only scans through the full
  pipeline: does "other" survive OCR errors?
"""

from __future__ import annotations

import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from documind.domain.geometry import BBox
from documind.extraction.doctype import classify
from documind.extraction.tokens import Token, group_lines, tokens_from_text_layer
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import LazyEngine, ocr_setup_id, process_bytes
from documind.sandbox import Sandbox
from documind.synth.invoice import make_invoice
from documind.synth.other_documents import OTHER_KINDS, make_other
from documind.synth.receipt import make_receipt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"
KINDS = ("invoice", "receipt", "other", "unknown")


def route_text_pdf(pdf: bytes) -> str:
    gray, words = read_pdf_page(pdf, 0, 100)
    h, w = gray.shape
    return classify(group_lines(tokens_from_text_layer(words, w, h)), h).kind


def route_words(words: list[dict]) -> str:
    """From a cached JSON output's words (boxes normalized to the page)."""
    size = 1000.0
    tokens = [
        Token(
            f"t{i}",
            wd["text"],
            BBox(*(wd["bbox"][k] * size for k in ("x0", "y0", "x1", "y1"))),
            wd["ocr_agreement"],
            wd["read_by"],
        )
        for i, wd in enumerate(words)
    ]
    return classify(group_lines(tokens), size).kind


def matrix(pairs: list[tuple[str, str]]) -> dict:
    counts = Counter(pairs)
    return {gold: {got: counts[(gold, got)] for got in KINDS} for gold in KINDS[:3]}


def text_set() -> list[tuple[str, str, str]]:
    rows = []
    manifest = ROOT / "eval" / "manifests" / "bench-v0-dev.jsonl"
    for line in manifest.read_text().splitlines():
        entry = json.loads(line)
        if entry["id"].startswith("inv-pdf"):
            rows.append(
                (entry["id"], "invoice", route_text_pdf((ROOT / entry["path"]).read_bytes()))
            )
    rows += [
        (f"invoice-{s}", "invoice", route_text_pdf(make_invoice(s).pdf)) for s in range(3000, 3040)
    ]
    rows += [
        (f"receipt-{s}", "receipt", route_text_pdf(make_receipt(s).pdf)) for s in range(3100, 3120)
    ]
    rows += [
        (f"{kind}-{s}", "other", route_text_pdf(make_other(s, kind)))
        for kind in OTHER_KINDS
        for s in range(4000, 4006)
    ]
    return rows


def cached_set() -> list[tuple[str, str, str]]:
    cache = ROOT / "var" / "calibration" / ocr_setup_id()
    rows = []
    for k, out in enumerate(json.loads((cache / "scans.json").read_text())):
        rows.append((f"scan-{k}", "invoice", route_words(out["words"])))
    for k, out in enumerate(json.loads((cache / "photos.json").read_text())):
        rows.append((f"photo-{k}", "receipt", route_words(out["words"])))
    manifest = [
        json.loads(x) for x in (ROOT / "eval/manifests/bench-v0-dev.jsonl").read_text().splitlines()
    ]
    for entry, out in zip(
        manifest, json.loads((cache / "bench_dev.json").read_text()), strict=True
    ):
        if out["source"]["path"] != "text_layer":
            rows.append((entry["id"], entry["type"], route_words(out["words"])))
    return rows


def scanned_others() -> list[tuple[str, str, str]]:
    rows = []
    engine, sandbox = LazyEngine(), Sandbox()
    try:
        for kind in OTHER_KINDS:
            for s in (4100, 4101):
                gray, _ = read_pdf_page(make_other(s, kind), 0, 200)
                buffer = io.BytesIO()
                Image.fromarray(gray).save(buffer, format="PDF", resolution=200)
                x = process_bytes(buffer.getvalue(), engine=engine, sandbox=sandbox).extraction
                rows.append((f"{kind}-{s}-scan", "other", x.document_type.kind))
                print(rows[-1], x.decision.reasons[-1:], flush=True)
    finally:
        engine.close()
        sandbox.close()
    return rows


def main() -> None:
    OUT.mkdir(exist_ok=True)
    sets = {"text_layer": text_set(), "ocr_cached": cached_set()}
    if "--no-scans" not in sys.argv:
        sets["ocr_lookalikes"] = scanned_others()
    report = {}
    for name, rows in sets.items():
        wrong = [r for r in rows if r[1] != r[2]]
        report[name] = {
            "documents": len(rows),
            "correct": len(rows) - len(wrong),
            "matrix": matrix([(g, k) for _, g, k in rows]),
            "wrong": wrong,
        }
        print(name, json.dumps({k: v for k, v in report[name].items()}))
    by_gold = defaultdict(list)
    for rows in sets.values():
        for _, gold, got in rows:
            by_gold[gold].append(got)
    report["DANGEROUS_other_routed_as_invoice_or_receipt"] = sum(
        got in ("invoice", "receipt") for got in by_gold["other"]
    )
    print(
        "other routed as invoice/receipt:", report["DANGEROUS_other_routed_as_invoice_or_receipt"]
    )
    (OUT / "report.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
