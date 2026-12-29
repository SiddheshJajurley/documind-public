"""E05: the evidence linker's oracle test (Stage 3.3, docs/PHASE3_DESIGN.md).

    python experiments/E05-grounding/run.py

Give the linker the **gold** values and ask where they are on the page:
- **recall:** the gold value is located somewhere (for OCR'd pages, OCR errors set a ceiling);
- **right place:** when the rules extracted the value correctly, one of the linker's locations
  overlaps the rules' own evidence box (both found the same words);
- **false grounding:** a gold value changed slightly (an amount +1 in the last digit, a date
  +1 day, a document number's last digit +1) is "located" anyway. Some are genuine (the changed
  amount may be printed elsewhere), so each is counted, not assumed wrong.

Documents: text PDFs (40 invoices, 20 receipts, bench-v0 dev's 20) and the cached OCR outputs of
the calibrator (60 damaged invoice scans, 64 receipt photos, bench-v0 dev's 40 OCR'd
documents), all from the default OCR setup.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from documind.domain.geometry import BBox
from documind.extraction.linker import ground
from documind.extraction.tokens import Token, group_lines, tokens_from_text_layer
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import ocr_setup_id
from documind.synth.invoice import make_invoice
from documind.synth.receipt import make_receipt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"
MONEY = ("subtotal", "tax", "total", "amount_paid")
DATES = ("date", "due_date")
TEXT = ("supplier_name", "document_number", "currency")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


calibration = _load("build_calibration", ROOT / "scripts" / "build_calibration.py")
bench = calibration.bench


def typed(name: str, gold: str) -> object:
    if name in MONEY:
        return Decimal(gold)
    if name in DATES:
        return dt.date.fromisoformat(gold)
    return gold


def perturbed(name: str, value: object) -> object:
    if isinstance(value, Decimal):
        return value + Decimal("0.01")
    if isinstance(value, dt.date):
        return value + dt.timedelta(days=1)
    if name == "document_number" and value[-1].isdigit():
        return value[:-1] + str((int(value[-1]) + 1) % 10)
    return None


def overlaps(a: BBox, b: BBox) -> bool:
    return min(a.x1, b.x1) > max(a.x0, b.x0) and min(a.y1, b.y1) > max(a.y0, b.y0)


def lines_from_words(words: list[dict]) -> list:
    tokens = [
        Token(
            f"t{i}",
            w["text"],
            BBox(*(w["bbox"][k] * 1000 for k in ("x0", "y0", "x1", "y1"))),
            w["ocr_agreement"],
            w["read_by"],
        )
        for i, w in enumerate(words)
    ]
    return group_lines(tokens)


def score_document(lines, gold: dict, rules: dict | None, group: str, stats) -> None:
    for name, g in gold.items():
        if g is None or name not in (*MONEY, *DATES, *TEXT):
            continue
        value = typed(name, str(g))
        found = [x for x in ground(value, lines) if x.located]
        s = stats[(group, name)]
        s["values"] += 1
        s["located"] += bool(found)
        if rules is not None and rules.get(name):
            s["rules_right"] += 1
            s["same_place"] += any(
                overlaps(t.box, box) for x in found for t in x.tokens for box in rules[name]
            )
        wrong = perturbed(name, value)
        if wrong is not None:
            s["perturbed"] += 1
            s["perturbed_located"] += any(x.located for x in ground(wrong, lines))


def evidence_boxes(out: dict, gold: dict) -> dict:
    """The rules' value boxes, for fields they got right (scaled like `lines_from_words`)."""
    from documind.evaluation.fields import score_field

    boxes = {}
    for name, f in out["fields"].items():
        if name in gold and gold[name] is not None and score_field(name, f["value"], gold[name]).tp:
            boxes[name] = [
                BBox(*(e["bbox"][k] * 1000 for k in ("x0", "y0", "x1", "y1")))
                for e in f["evidence"]
                if e["role"] == "value"
            ]
    return boxes


def main() -> None:
    stats: dict = defaultdict(lambda: defaultdict(int))
    # Text PDFs: gold from the generators; rules' boxes are not compared here.
    text_docs = [(make_invoice(s).pdf, bench.invoice_gold(s)["fields"]) for s in range(3000, 3040)]
    text_docs += [(make_receipt(s).pdf, bench.receipt_gold(s)["fields"]) for s in range(3100, 3120)]
    for pdf, gold in text_docs:
        gray, words = read_pdf_page(pdf, 0, 100)
        h, w = gray.shape
        score_document(
            group_lines(tokens_from_text_layer(words, w, h)), gold, None, "text_layer", stats
        )
    # OCR'd pages, from the calibrator's cache (the same documents, in the same order).
    cache = ROOT / "var" / "calibration" / ocr_setup_id()
    for source, docs in (
        ("scans", calibration.scan_docs()),
        ("photos", calibration.photo_docs()),
        ("bench_dev", calibration.bench_docs()),
    ):
        outputs = json.loads((cache / f"{source}.json").read_text())
        for doc, out in zip(docs, outputs, strict=True):
            group = "ocr" if out["source"]["path"] != "text_layer" else "text_layer"
            gold = {k: v for k, v in doc["fields"].items()}
            score_document(
                lines_from_words(out["words"]), gold, evidence_boxes(out, gold), group, stats
            )
    report: dict = {}
    for group in ("text_layer", "ocr"):
        rows = {name: dict(s) for (g, name), s in stats.items() if g == group}
        total = defaultdict(int)
        for s in rows.values():
            for k, v in s.items():
                total[k] += v
        report[group] = {
            "values": total["values"],
            "recall": round(total["located"] / total["values"], 4),
            "same_place_as_rules": (
                round(total["same_place"] / total["rules_right"], 4)
                if total["rules_right"]
                else None
            ),
            "perturbed_located": f"{total['perturbed_located']}/{total['perturbed']}",
            "by_field": rows,
        }
        print(group, json.dumps({k: v for k, v in report[group].items() if k != "by_field"}))
        for name, s in sorted(rows.items()):
            print(f"   {name:16s} {s}")
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
