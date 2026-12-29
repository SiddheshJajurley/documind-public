"""Learn how wide a receipt's text is, in characters, to route receipts that print no title or
receipt wording (docs/PHONE_PHOTO_FIXES_DESIGN.md, part 2; ADR-0055).

    python scripts/build_routing.py    # -> src/documind/lexicon/routing.json

Receipt paper is narrow: a line holds about 30-48 characters; an A4 invoice holds 70-100. The
width of a page's text, divided by its median character width, is measured on
- CORD **train** receipts (800), from their word boxes;
- FATURA **train** invoices (30 templates, 5 instances each), from their single-line fields
  (FATURA's word boxes cover whole fields, so the character width comes from those lines).
The threshold is the width that misroutes the smallest share of each, weighted equally. Never
dev or test data; WildReceipt is only measured, never learned from.
"""

from __future__ import annotations

import glob
import importlib.util
import json
import statistics
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "documind" / "lexicon" / "routing.json"
INSTANCES = range(0, 200, 40)  # FATURA instances per template: one layout, five fillings


def _width(spans: list[tuple[str, float, float]]) -> float | None:
    """(text, x0, x1) per word -> the text block's width in median character widths. The same
    measure as `doctype.text_width_chars`: outer 2% of word edges left out, words of 2+ chars."""
    spans = [s for s in spans if len(s[0]) >= 2 and s[2] > s[1]]
    if len(spans) < 5:
        return None
    char = statistics.median((x1 - x0) / len(text) for text, x0, x1 in spans)
    left, right = sorted(s[1] for s in spans), sorted(s[2] for s in spans)
    k = max(1, len(spans) // 50)
    return (right[-k] - left[k - 1]) / char


def cord_train() -> list[float]:
    import pyarrow.parquet as pq

    out = []
    for path in sorted(glob.glob(str(ROOT / "var/datasets/cord-v2/train-*.parquet"))):
        for row in pq.read_table(path, columns=["ground_truth"]).to_pylist():
            spans = []
            for line in json.loads(row["ground_truth"])["valid_line"]:
                for w in line["words"]:
                    q = w["quad"]
                    spans.append((w["text"], min(q["x1"], q["x4"]), max(q["x2"], q["x3"])))
            if (width := _width(spans)) is not None:
                out.append(width)
    return out


def fatura_train() -> list[float]:
    spec = importlib.util.spec_from_file_location("mb", ROOT / "scripts" / "make_bench_real.py")
    mb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mb)
    out = []
    with zipfile.ZipFile(mb.FATURA_ZIP) as z:
        for t in mb.fatura_templates()["train"]:
            for i in INSTANCES:
                name = f"{mb.FATURA_ROOT}/Annotations/Original_Format/Template{t}_Instance{i}.json"
                try:
                    annotation = json.loads(z.read(name))
                except KeyError:
                    continue
                spans = []
                for part in annotation.values():
                    if not isinstance(part, dict) or "text" not in part or "bbox" not in part:
                        continue
                    lines = [x for x in part["text"].split("\n") if x.strip()]
                    if len(lines) == 1 and len(lines[0]) >= 6:
                        (x0, _), (x1, _) = part["bbox"]
                        spans.append((lines[0], x0, x1))
                # Each field is one "word" here: its character width is what is wanted.
                if len(spans) >= 3:
                    char = statistics.median((x1 - x0) / len(text) for text, x0, x1 in spans)
                    left = min(s[1] for s in spans)
                    right = max(s[2] for s in spans)
                    out.append((right - left) / char)
    return out


def threshold(receipts: list[float], invoices: list[float]) -> tuple[float, float, float]:
    """The width that minimizes (receipts above it) + (invoices at or below it), each as a
    share of its own set; the middle of the best run of candidate widths."""

    def cost(t: float) -> float:
        return sum(w > t for w in receipts) / len(receipts) + sum(w <= t for w in invoices) / len(
            invoices
        )

    candidates = [float(t) for t in range(10, 120)]
    best = min(cost(t) for t in candidates)
    run = [t for t in candidates if cost(t) == best]
    t = run[len(run) // 2]
    receipt_error = sum(w > t for w in receipts) / len(receipts)
    invoice_error = sum(w <= t for w in invoices) / len(invoices)
    return t, receipt_error, invoice_error


def main() -> int:
    receipts, invoices = cord_train(), fatura_train()
    t, receipt_error, invoice_error = threshold(receipts, invoices)
    data = {
        "source": "CORD train receipts and FATURA train invoices (scripts/build_routing.py)",
        "narrow_text_chars": t,
        "receipts": len(receipts),
        "invoices": len(invoices),
        "receipts_wider": round(receipt_error, 4),
        "invoices_narrower": round(invoice_error, 4),
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
