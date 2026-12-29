"""Build bench-real (docs/REAL_DOCUMENTS_CHECK_DESIGN.md, ADR-0045): public data made by others,
the baseline Phase 5's models are compared against.

    python scripts/make_bench_real.py

Inputs (downloaded once into var/datasets/, never committed; see eval/datasets/*/dataset.yaml):
- CORD v2: real Indonesian receipts. dev = its validation split (100), test = its test split
  (100). Its train split is reserved for Phase 5 training.
- FATURA: invoices from 50 templates, split **by template**: 30 reserved for Phase 5 training,
  10 for dev (5 images each), 10 for test (10 images each), chosen with a fixed seed.

Gold (format v1, eval/LABELING_GUIDE.md) lists `scored_fields`: only the fields the dataset labels
are scored. Conversion rules:
- **CORD amounts** are rupiah, printed as "45,500", "23.000" or "8.100": whole rupiah, the dot or
  comma a thousands separator; "45.500,00" also reads 45500. A value fitting none of these (a
  group that is not three digits, a list of values) is left unscored, never guessed. Labelled:
  total (`total.total_price`), subtotal (`sub_total.subtotal_price`), tax
  (`sub_total.tax_price`), and the item rows (`menu`: name, count, price, then each sub-item that
  prints its own price) when every row's price converts. No date, receipt number or supplier
  name exists in CORD.
- **FATURA** box texts carry their label words: the value is cut out of them ("TOTAL : 653.95 $"
  gives 653.95; "Invoice Date: 23-Feb-2014" gives 2014-02-23; the number after "INVOICE #",
  "INVOICE ID" or "Invoice number"; the seller's first line). "BALANCE DUE" counts as the total.
  A currency is scored only when printed as a code (EUR, USD): "$" alone stays unscored. A field
  the template does not print is not scored. FATURA's values are random, not consistent (a total
  below subtotal + tax, a due date before the date), so it tests reading, not the arithmetic.

Deterministic: building twice gives the same files and manifests; the test manifest's sha256 goes
to eval/manifests/FROZEN.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

from documind.evaluation.manifests import canonical_sha256

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "var" / "datasets"
OUT = ROOT / "var" / "bench-real"
CORD_LICENSE = "CC BY 4.0 (CORD v2, NAVER Clova AI; huggingface.co/datasets/naver-clova-ix/cord-v2)"
AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})?|\d+")


def rupiah(text) -> str | None:
    """A CORD amount as a whole-rupiah decimal string, or None when it cannot be read safely."""
    if not isinstance(text, str):
        return None
    t = re.sub(r"(?i)\b(rp|idr)\.?", "", text).replace(" ", "").strip()
    negative = t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    t = t.strip("-()")
    if not t or not AMOUNT.fullmatch(t):
        return None
    groups = re.split(r"[.,]", t)
    seps = re.findall(r"[.,]", t)
    if len(groups) > 1 and len(groups[-1]) == 2:
        # "45.500,00": the last separator differs from the others and is followed by cents.
        if len(seps) < 2 or seps[-1] == seps[-2] or groups[-1] != "00":
            return None
        groups = groups[:-1]
    if any(len(g) != 3 for g in groups[1:]):
        return None
    value = int("".join(groups))
    return f"{-value if negative else value}.00"


def cord_gold(gt: dict) -> dict:
    parse = gt["gt_parse"]
    fields = {
        "total": rupiah((parse.get("total") or {}).get("total_price")),
        "subtotal": rupiah((parse.get("sub_total") or {}).get("subtotal_price")),
        "tax": rupiah((parse.get("sub_total") or {}).get("tax_price")),
    }
    scored = [name for name, value in fields.items() if value is not None]
    menu = parse.get("menu") or []
    menu = [menu] if isinstance(menu, dict) else menu
    # Sub-items with their own printed price ("+ Ice 1.000") are rows on the receipt, after their
    # item; sub-items without a price ("100%", "Less ice") are not (ADR-0046).
    rows = []
    for row in menu:
        rows.append(row)
        subs = row.get("sub") or []
        rows += [x for x in ([subs] if isinstance(subs, dict) else subs) if "price" in x]
    items = []
    for row in rows:
        price = rupiah(row.get("price"))
        if price is None:
            items = []  # one row unreadable: the items are not scored at all
            break
        count = row.get("cnt")
        items.append(
            {
                "description": row.get("nm") if isinstance(row.get("nm"), str) else None,
                "quantity": int(count) if isinstance(count, str) and count.isdigit() else None,
                "unit_price": None,
                "amount": price,
            }
        )
    return {
        "pages": [1, 1],
        "kind": "receipt",
        "fields": {k: v for k, v in fields.items() if v is not None},
        "scored_fields": scored,
        "line_items": items,
    }


def cord_documents(split: str, source: str) -> list[tuple[str, bytes, str, dict, str]]:
    table = pq.read_table(DATA / "cord-v2" / f"{source}.parquet")
    out = []
    for k, row in enumerate(table.to_pylist()):
        image = Image.open(io.BytesIO(row["image"]["bytes"]))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=95)
        gold = cord_gold(json.loads(row["ground_truth"]))
        out.append((f"cord-{split}-{k:03d}", buffer.getvalue(), "jpg", gold, "cord"))
    return out


FATURA_LICENSE = "CC BY 4.0 (FATURA, Limam et al. 2023; zenodo.org/records/10371464)"
FATURA_ZIP = DATA / "fatura" / "FATURA2.zip"
FATURA_ROOT = "invoices_dataset_final"
FATURA_SPLITS = {"train": 30, "dev": 10, "test": 10}  # templates; train is Phase 5's
FATURA_IMAGES = {"dev": 5, "test": 10}  # images per template
MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTHS = {m: i for i, m in enumerate(MONTH_NAMES, 1)}


def fatura_templates() -> dict[str, list[int]]:
    """The 50 templates, shuffled with a fixed seed: 30 for Phase 5 training, 10 dev, 10 test."""
    import random

    templates = list(range(1, 51))
    random.Random(20261029).shuffle(templates)
    out, start = {}, 0
    for name, n in FATURA_SPLITS.items():
        out[name] = sorted(templates[start : start + n])
        start += n
    return out


def _fatura_amount(text: str | None) -> str | None:
    found = re.findall(r"\d[\d,]*\.\d{2}(?!\d)", text or "")
    return f"{Decimal(found[-1].replace(',', '')):.2f}" if found else None


def _fatura_date(text: str | None) -> str | None:
    m = re.search(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", text or "")
    if not m or m[2].lower() not in MONTHS:
        return None
    return f"{int(m[3]):04d}-{MONTHS[m[2].lower()]:02d}-{int(m[1]):02d}"


def _fatura_number(text: str | None) -> str | None:
    m = re.search(r"(?i)(?:invoice\s*(?:#|id|number|no\.?))\s*:?\s*(\S+)", text or "")
    return m[1] if m and any(ch.isdigit() for ch in m[1]) else None


def _fatura_currency(text: str | None) -> str | None:
    m = re.search(r"\b(EUR|USD|GBP|INR)\b", text or "")
    return m[1] if m else None  # "$" alone is ambiguous: DocuMind leaves it missing, not scored


AMOUNT_KEYS = ("TOTAL", "SUB_TOTAL", "TAX")


def fatura_gold(annotation: dict) -> dict:
    def text(key: str) -> str | None:
        value = annotation.get(key)
        return value.get("text") if isinstance(value, dict) else None

    seller = (text("SELLER_NAME") or "").split("\n")[0].strip() or None
    fields = {
        "supplier_name": seller,
        "document_number": _fatura_number(text("NUMBER")),
        "date": _fatura_date(text("DATE")),
        "due_date": _fatura_date(text("DUE_DATE")),
        "currency": _fatura_currency(" ".join(filter(None, (text(k) for k in AMOUNT_KEYS)))),
        "subtotal": _fatura_amount(text("SUB_TOTAL")),
        "tax": _fatura_amount(text("TAX")),
        "total": _fatura_amount(text("TOTAL")),
    }
    return {
        "pages": [1, 1],
        "kind": "invoice",
        "fields": {k: v for k, v in fields.items() if v is not None},
        "scored_fields": [k for k, v in fields.items() if v is not None],
        "line_items": [],  # FATURA boxes the table as a whole: rows are not labelled
    }


def fatura_documents(split: str) -> list[tuple[str, bytes, str, dict, str, str]]:
    """FATURA's white-background images (`images/`), its own annotation format."""
    import random
    import zipfile

    out = []
    with zipfile.ZipFile(FATURA_ZIP) as z:
        for t in fatura_templates()[split]:
            rng = random.Random(f"fatura-{split}-{t}")
            for i in sorted(rng.sample(range(200), FATURA_IMAGES[split])):
                stem = f"Template{t}_Instance{i}"
                data = z.read(f"{FATURA_ROOT}/images/{stem}.jpg")
                annotation = json.loads(
                    z.read(f"{FATURA_ROOT}/Annotations/Original_Format/{stem}.json")
                )
                gold = fatura_gold(annotation)
                out.append((f"fatura-{split}-t{t:02d}-i{i:03d}", data, "jpg", gold,
                            f"fatura-template-{t:02d}", FATURA_LICENSE))  # fmt: skip
    return out


class Writer:
    def __init__(self, split: str) -> None:
        self.split, self.entries = split, []
        self.folder = OUT / split
        self.folder.mkdir(parents=True, exist_ok=True)

    def add(self, doc_id: str, data: bytes, ext: str, gold: dict, group: str, license_: str):
        path, gold_path = self.folder / f"{doc_id}.{ext}", self.folder / f"{doc_id}.gold.json"
        path.write_bytes(data)
        gold_path.write_text(json.dumps({"documents": [gold]}, indent=1), encoding="utf-8")
        self.entries.append(
            {
                "id": doc_id,
                "path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "split": self.split,
                "gold": gold_path.relative_to(ROOT).as_posix(),
                "license": license_,
                "group": group,
                "type": gold["kind"],
                "degradations": [],
                "layout": "real" if group == "cord" else "unseen-template",
                # The locale of where the documents come from (ADR-0046): rupiah have no cents.
                "settings": {"decimal_hint": "none"} if group == "cord" else {},
            }
        )


def main() -> None:
    manifests = ROOT / "eval" / "manifests"
    for split, cord_source in (("dev", "validation"), ("test", "test")):
        w = Writer(split)
        for doc_id, data, ext, gold, group in cord_documents(split, cord_source):
            w.add(doc_id, data, ext, gold, group, CORD_LICENSE)
        for doc_id, data, ext, gold, group, license_ in fatura_documents(split):
            w.add(doc_id, data, ext, gold, group, license_)
        path = manifests / f"bench-real-{split}.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in w.entries), encoding="utf-8")
        print(f"{split}: {len(w.entries)} files -> {path.relative_to(ROOT)}")
    frozen = canonical_sha256(manifests / "bench-real-test.jsonl")
    lines = [
        line
        for line in (manifests / "FROZEN").read_text(encoding="utf-8").splitlines()
        if not line.endswith("bench-real-test.jsonl")
    ]
    (manifests / "FROZEN").write_text(
        "\n".join([*lines, f"{frozen}  bench-real-test.jsonl"]) + "\n", encoding="utf-8"
    )
    print("test manifest frozen:", frozen)


if __name__ == "__main__":
    main()
