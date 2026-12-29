"""E33 (ADR-0065): why FATURA train fails R-ARITH-002 and R-DATE-002. Cache only, no OCR.

1. For each failure, were all the values the rule uses read correctly (against the gold)?
2. The gold labels alone: do FATURA's own amounts add up, and is the due date after the date?
"""

import collections
import importlib.util
import json
from decimal import Decimal
from pathlib import Path

from documind.evaluation.fields import score_field

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("fatura_train", "fatura_train_more", "fatura_train_extra")
NAMES = {"R-ARITH-002": ("subtotal", "tax", "total"), "R-DATE-002": ("date", "due_date")}


def load_number_check():
    spec = importlib.util.spec_from_file_location("nc", ROOT / "scripts/build_number_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_right(name: str, read: dict, gold: dict) -> bool:
    """Right when both are empty, or the read value scores as the gold's."""
    if read.get(name) is None or gold.get(name) is None:
        return read.get(name) is None and gold.get(name) is None
    return score_field(name, read[name], gold[name]).tp == 1


def failures(nc) -> collections.Counter:
    counts = collections.Counter()
    for source in SOURCES:
        outputs = nc.cached(source)
        for doc in nc.golds(source):
            results = outputs.get(doc["key"], [])[:1]
            if not results or results[0]["domain"] == "text_layer":
                continue
            out = results[0]["out"]
            read = {k: (v or {}).get("value") for k, v in out["fields"].items()}
            counts["documents"] += 1
            for check in out["validation"]:
                if check["outcome"] == "fail" and check["rule"] in NAMES:
                    right = all(read_right(n, read, doc["fields"]) for n in NAMES[check["rule"]])
                    counts[f"{check['rule']} {'values right' if right else 'a value wrong'}"] += 1
    return counts


def gold_consistency(nc) -> collections.Counter:
    counts = collections.Counter()
    for source in SOURCES:
        for doc in nc.golds(source):
            gold = doc["fields"]
            sub, tax, total = (
                Decimal(gold[k]) if gold.get(k) else None for k in ("subtotal", "tax", "total")
            )
            if sub is not None and total is not None:
                counts["has subtotal and total"] += 1
                counts["adds up"] += total == sub or (tax is not None and sub + tax == total)
            if gold.get("date") and gold.get("due_date"):
                counts["has both dates"] += 1
                counts["due before date"] += gold["due_date"] < gold["date"]
    return counts


if __name__ == "__main__":
    nc = load_number_check()
    print("failures:", json.dumps(failures(nc), indent=1))
    print("gold:", json.dumps(gold_consistency(nc), indent=1))
