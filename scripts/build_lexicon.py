"""Learn DocuMind's label words from **training data only** (docs/ACCURATE_LIGHT_DESIGN.md fix 3,
docs/WORD_UNDERSTANDING_DESIGN.md), instead of typing them in.

    python scripts/fetch_datasets.py --train    # CORD's train split, once
    python scripts/build_lexicon.py             # -> src/documind/lexicon/labels_learned.json

CORD v2 marks, on every receipt line, which words are the *key* ("Total", "PB1", "Kembali") and
which category the line belongs to (`total.total_price`, `sub_total.tax_price`...). The builder
counts key phrase -> category over the **800 training receipts** and keeps a phrase when:
- it is 1-3 words (DocuMind's label length) once normalized like a label, with no bare number
  after its first word ("tax 1000" may be the amount itself),
- it is seen at least MIN_COUNT times and has at least MIN_CHARS characters,
- at least MIN_PURITY of its uses are one category.

The only fixed part is the schema mapping CORD category -> DocuMind meaning (CATEGORY_TO_FIELD):
which field, an adjustment of the total, a receipt signal (cash, change), or "not a field".
Built-in labels win: a learned phrase never redefines a phrase DocuMind already knows. CORD's
validation and test splits (bench-real dev and test) are never read.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from documind.extraction.labels import LABELS, NOT_A_FIELD, _label_word  # noqa: E402

DATA = ROOT / "var" / "datasets" / "cord-v2"
OUT = ROOT / "src" / "documind" / "lexicon" / "labels_learned.json"
MIN_COUNT = 5  # 3-4 sightings let in table headers ("amount", "other")
MIN_CHARS = 3  # a one-word label of 2 letters ("tl", "cg") is too easily OCR noise
MIN_PURITY = 0.9
CATEGORY_TO_FIELD = {
    "total.total_price": "total",
    "sub_total.subtotal_price": "subtotal",
    "sub_total.tax_price": "tax",
    "sub_total.service_price": "service_charge",
    "sub_total.discount_price": "discount",
    "total.creditcardprice": "amount_paid",  # paid by card: the amount paid
    "total.emoneyprice": "amount_paid",
    "total.cashprice": "receipt_signal",  # cash tendered: not the amount paid, but a receipt
    "total.changeprice": "receipt_signal",  # change given back
    "total.menuqty_cnt": None,  # "Total items": not a field
    "total.menutype_cnt": None,
}


def phrases(parquets: list[Path]) -> dict[str, Counter]:
    import pyarrow.parquet as pq

    counts: dict[str, Counter] = defaultdict(Counter)
    for path in parquets:
        for row in pq.read_table(path, columns=["ground_truth"]).to_pylist():
            for line in json.loads(row["ground_truth"])["valid_line"]:
                if line["category"] not in CATEGORY_TO_FIELD:
                    continue
                keys = [_label_word(w["text"]) for w in line["words"] if w.get("is_key")]
                keys = [k for k in keys if k]
                # "Tax 1.000" marked as key reads "tax 1000": a number after the first word may be
                # the amount itself, so such phrases are not labels ("pb1" alone is kept).
                if 1 <= len(keys) <= 3 and not any(k.isdigit() for k in keys[1:]):
                    counts[" ".join(keys)][line["category"]] += 1
    return counts


def main() -> int:
    parquets = sorted(DATA.glob("train-*.parquet"))
    if len(parquets) != 4:
        print("CORD train missing: python scripts/fetch_datasets.py --train", file=sys.stderr)
        return 1
    known = {p for ps in LABELS.values() for p in ps} | set(NOT_A_FIELD)
    learned, skipped = {}, {}
    for phrase, cats in sorted(phrases(parquets).items()):
        total = sum(cats.values())
        category, n = cats.most_common(1)[0]
        meaning = CATEGORY_TO_FIELD[category]
        if total < MIN_COUNT or n / total < MIN_PURITY or len(phrase) < MIN_CHARS:
            skipped[phrase] = dict(cats)
            continue
        if phrase in known:
            continue  # built-in labels win
        learned[phrase] = {"meaning": meaning, "count": total, "purity": round(n / total, 3)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "source": "CORD v2 train (800 receipts, CC BY 4.0), key words per line category",
                "rule": f"count >= {MIN_COUNT}, purity >= {MIN_PURITY}, >= {MIN_CHARS} chars, "
                "1-3 words, no number after the first word, built-ins win",
                "data": "checksums in scripts/fetch_datasets.py (--train)",
                "labels": learned,
                "ambiguous_or_rare": len(skipped),
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    by_meaning = Counter(v["meaning"] for v in learned.values())
    print(f"learned {len(learned)} phrases {dict(by_meaning)}; {len(skipped)} rare or ambiguous")
    for phrase, v in sorted(learned.items(), key=lambda kv: -kv[1]["count"])[:25]:
        print(f"  {phrase!r:28} -> {v['meaning']} ({v['count']}x, {v['purity']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
