"""bench-wild: real receipts photographed with phones (WildReceipt), for **local evaluation only**.

    python scripts/make_bench_wild.py   # -> var/bench-wild/ and eval/manifests/bench-wild-*

WildReceipt (Sun et al., "Spatial Dual-Modality Graph Reasoning for Key Information Extraction",
2021; released with MMOCR) has no stated licence: not in the paper, not in the archive. Your
decision (2026-11-03): use it to measure DocuMind on this laptop only. Never train on it; never
commit or share its images or values (var/ is not committed; only scores go in reports).

From its 472 **test** receipts, shuffled with a fixed seed: 100 for dev, 100 for a frozen test
split (run once per system, at the end). Its train receipts are not used.

Gold, from the word boxes WildReceipt labels:
- supplier_name: the Store_name_value words, top to bottom;
- date: the Date_value text, only when its order is certain (year first, day > 12, or day =
  month);
- subtotal, tax, total: the last amount with cents in their value words;
- line items: each Prod_item_value with the Prod_price_value on the same line to its right (and
  its Prod_quantity_value when there is one).
WildReceipt writes words without their spaces ("KOREANRESTAURANT"), so the gold says
`spaces_unreliable`: names are compared with spaces removed. Each receipt's settings say
date_order MDY (most are US receipts; others are scored only where the gold date is certain).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import re
import sys
import tarfile
from decimal import Decimal
from pathlib import Path

from documind.evaluation.manifests import canonical_sha256

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "var" / "datasets" / "wildreceipt" / "wildreceipt.tar"
OUT = ROOT / "var" / "bench-wild"
LICENSE = "no stated licence: local evaluation only (WildReceipt, Sun et al. 2021, MMOCR)"
SPLITS = {"dev": 100, "test": 100}
SEED = 20261103
LABELS = {1: "store", 7: "date", 11: "item", 13: "quantity", 15: "price", 17: "subtotal",
          19: "tax", 23: "total"}  # fmt: skip
AMOUNT = re.compile(r"\d[\d,]*\.\d{2}(?!\d)")
DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})(?!\d)")
YEAR_FIRST = re.compile(r"(?<!\d)(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})(?!\d)")


def _box(a: dict) -> tuple[float, float, float, float]:
    xs, ys = a["box"][0::2], a["box"][1::2]
    return min(xs), min(ys), max(xs), max(ys)


def _amount(texts: list[str]) -> str | None:
    found = AMOUNT.findall(" ".join(texts))
    return f"{Decimal(found[-1].replace(',', '')):.2f}" if found else None


def _date(texts: list[str]) -> str | None:
    """Only a date whose order is certain: WildReceipt mixes US and other receipts, so 05/10/2016
    (May 10 or 5 October) is left out; 25/10/2016 or 10/25/2016 is kept. A year-first date
    (2016-01-22) is certain; read as day-month-year it was wrong (fixed 2026-11-03, ADR-0054)."""
    if y := YEAR_FIRST.search(" ".join(texts)):
        try:
            return dt.date(int(y[1]), int(y[2]), int(y[3])).isoformat()
        except ValueError:
            return None
    m = DATE.search(" ".join(texts))
    if not m:
        return None
    a, b, year = int(m[1]), int(m[2]), int(m[3])
    year += 2000 if year < 100 else 0
    readings = set()
    for month, day in ((a, b), (b, a)):
        try:
            readings.add(dt.date(year, month, day).isoformat())
        except ValueError:
            pass
    return readings.pop() if len(readings) == 1 else None


def _same_line(a: tuple, b: tuple) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return overlap > 0.5 * min(a[3] - a[1], b[3] - b[1])


def gold_of(record: dict) -> dict:
    words: dict[str, list[tuple[tuple, str]]] = {}
    for a in record["annotations"]:
        if a["label"] in LABELS:
            words.setdefault(LABELS[a["label"]], []).append((_box(a), a["text"]))
    for found in words.values():
        found.sort(key=lambda w: (w[0][1], w[0][0]))
    text = {k: [t for _, t in v] for k, v in words.items()}
    store = " ".join(text.get("store", [])) or None
    fields = {
        "supplier_name": store,
        "date": _date(text.get("date", [])),
        "subtotal": _amount(text.get("subtotal", [])),
        "tax": _amount(text.get("tax", [])),
        "total": _amount(text.get("total", [])),
    }
    items = []
    for box, name in words.get("item", []):
        prices = [w for w in words.get("price", []) if _same_line(box, w[0]) and w[0][0] > box[2]]
        amount = _amount([t for _, t in prices]) if prices else None
        if amount is None:
            continue
        quantities = [t for b, t in words.get("quantity", []) if _same_line(box, b)]
        quantity = next((int(q) for q in quantities if q.isdigit()), None)
        items.append({"description": name, "quantity": quantity, "unit_price": None,
                      "amount": amount})  # fmt: skip
    return {
        "pages": [1, 1],
        "kind": "receipt",
        "spaces_unreliable": True,
        "fields": {k: v for k, v in fields.items() if v is not None},
        "scored_fields": [k for k, v in fields.items() if v is not None],
        "line_items": items,
    }


def main() -> int:
    if not DATA.exists():
        print("needs var/datasets/wildreceipt/wildreceipt.tar (download.openmmlab.com)")
        return 1
    manifests = ROOT / "eval" / "manifests"
    with tarfile.open(DATA) as tar:
        records = [
            json.loads(x) for x in tar.extractfile("wildreceipt/test.txt").read().splitlines()
        ]
        records.sort(key=lambda r: r["file_name"])
        random.Random(SEED).shuffle(records)
        start = 0
        for split, n in SPLITS.items():
            folder = OUT / split
            folder.mkdir(parents=True, exist_ok=True)
            entries = []
            for k, record in enumerate(records[start : start + n]):
                data = tar.extractfile(f"wildreceipt/{record['file_name']}").read()
                doc_id = f"wild-{split}-{k:03d}"
                ext = Path(record["file_name"]).suffix.lstrip(".").lower()
                path, gold_path = folder / f"{doc_id}.{ext}", folder / f"{doc_id}.gold.json"
                path.write_bytes(data)
                gold = gold_of(record)
                gold_path.write_text(json.dumps({"documents": [gold]}, indent=1), encoding="utf-8")
                entries.append({
                    "id": doc_id, "path": path.relative_to(ROOT).as_posix(),
                    "sha256": hashlib.sha256(data).hexdigest(), "split": split,
                    "gold": gold_path.relative_to(ROOT).as_posix(), "license": LICENSE,
                    "group": "wildreceipt", "type": "receipt", "degradations": [],
                    "layout": "real", "settings": {"date_order": "MDY"},
                })  # fmt: skip
            start += n
            path = manifests / f"bench-wild-{split}.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
            print(f"{split}: {len(entries)} receipts -> {path.relative_to(ROOT)}")
    frozen = canonical_sha256(manifests / "bench-wild-test.jsonl")
    lines = [
        line
        for line in (manifests / "FROZEN").read_text(encoding="utf-8").splitlines()
        if not line.endswith("bench-wild-test.jsonl")
    ]
    (manifests / "FROZEN").write_text(
        "\n".join([*lines, f"{frozen}  bench-wild-test.jsonl"]) + "\n", encoding="utf-8"
    )
    print("test manifest frozen:", frozen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
