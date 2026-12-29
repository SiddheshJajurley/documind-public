"""Generate bench-v1 (docs/BENCH_V1_DESIGN.md, ADR-0040): files and gold labels into
var/bench-v1/ (never committed), manifests into eval/manifests/, the test manifest's sha256 into
eval/manifests/FROZEN.

    python scripts/make_bench_v1.py

Per split, the same recipe with different seeds (dev 40000+, test 80000+; no experiment so far
used them). The test split also gets 20 held-out layouts (`synth.heldout`), never run through the
pipeline before the final run. Deterministic: building twice gives byte-identical files.

Gold, version 1: {"documents": [{"pages": [from, to], "kind": ..., "fields": {...} | null,
"line_items": [...]}]}. `fields: null` (look-alikes) means only the decision is scored: never
accepted.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import sys
import time
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from documind.evaluation.manifests import canonical_sha256
from documind.pdf.text_layer import read_pdf_page
from documind.synth.degrade import Degradation, degrade
from documind.synth.heldout import (
    make_heldout_credit_note,
    make_heldout_delivery_note,
    make_heldout_invoice,
)
from documind.synth.hostile import HOSTILE_KINDS, make_hostile
from documind.synth.invoice import make_invoice
from documind.synth.invoice_unseen import make_unseen_invoice
from documind.synth.multipage import _merge, make_long_invoice
from documind.synth.notes import CREDIT_STYLES, make_credit_note, make_delivery_note
from documind.synth.other_documents import OTHER_KINDS, make_other
from documind.synth.receipt import make_receipt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from make_bench_v0 import (  # noqa: E402  (bench-v0's photo and gold helpers, unchanged)
    PHOTOS,
    SCAN_DPI,
    SCANS,
    invoice_gold,
    photo_jpeg,
    receipt_gold,
)

SPLITS = {"dev": 40_000, "test": 80_000}
LICENSE = "synthetic (ours)"
FIXED = time.gmtime(1767225600)  # 2026-01-01: Pillow would otherwise stamp the current time
COMMON = (
    "supplier_name",
    "document_number",
    "date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "amount_paid",
)


def scan(pdf: bytes, damage: Degradation, seed: int) -> bytes:
    """Every page rendered at 200 DPI and damaged, as one image-only PDF."""
    doc = pdfium.PdfDocument(pdf)
    pages = len(doc)
    doc.close()
    images = []
    for k in range(pages):
        gray, _ = read_pdf_page(pdf, k, SCAN_DPI)
        damaged = degrade(gray, damage, seed=seed + k)
        images.append((Image.fromarray(damaged), SCAN_DPI * damaged.shape[1] / gray.shape[1]))
    buffer = io.BytesIO()
    first, resolution = images[0]
    first.save(
        buffer,
        format="PDF",
        resolution=resolution,
        save_all=True,
        append_images=[im for im, _ in images[1:]],
        creationDate=FIXED,
        modDate=FIXED,
    )
    return buffer.getvalue()


def pages_of(pdf: bytes) -> int:
    doc = pdfium.PdfDocument(pdf)
    n = len(doc)
    doc.close()
    return n


def fields(values: dict) -> dict:
    """The gold fields: every common field (null when the page prints none) plus the type's."""
    return {name: values.get(name) for name in COMMON} | {
        k: v for k, v in values.items() if k not in COMMON
    }


def one(kind: str, values: dict | None, items: list | None = None, pages: int = 1) -> dict:
    return {
        "pages": [1, pages],
        "kind": kind,
        "fields": None if values is None else fields(values),
        "line_items": items or [],
    }


def v0(gold: dict, kind: str) -> dict:
    return one(kind, gold["fields"], gold["line_items"])


def credit(seed: int, style: str | None = None):
    note = make_credit_note(seed, style)
    return note, one("credit_note", note.gold)


def delivery(seed: int, with_total: bool | None = None):
    note = make_delivery_note(seed, with_total)
    items = [
        {"description": None, "quantity": q, "unit_price": None, "amount": None}
        for q in note.quantities
    ]
    return note, one("delivery_note", note.gold, items)


def batch(parts: list[tuple[str, int]]) -> tuple[bytes, dict]:
    pdfs, documents, page = [], [], 1
    for kind, seed in parts:
        if kind == "invoice":
            pdf, doc = make_invoice(seed).pdf, v0(invoice_gold(seed), "invoice")
        elif kind == "receipt":
            pdf, doc = make_receipt(seed).pdf, v0(receipt_gold(seed), "receipt")
        elif kind == "credit_note":
            note, doc = credit(seed)
            pdf = note.pdf
        elif kind == "delivery_note":
            note, doc = delivery(seed)
            pdf = note.pdf
        else:  # a 2-page invoice
            long = make_long_invoice(seed, 2, markers=True)
            pdf, doc = long.pdf, one("invoice", long.gold[0]["fields"], pages=2)
        n = pages_of(pdf)
        doc["pages"] = [page, page + n - 1]
        pdfs.append(pdf)
        documents.append(doc)
        page += n
    return _merge(pdfs), {"documents": documents}


class Writer:
    def __init__(self, split: str) -> None:
        self.split, self.entries = split, []
        self.folder = ROOT / "var" / "bench-v1" / split
        self.folder.mkdir(parents=True, exist_ok=True)

    def add(self, doc_id: str, ext: str, data: bytes, gold: dict, group: str, **meta) -> None:
        if "documents" not in gold:
            gold = {"documents": [gold]}
        path, gold_path = self.folder / f"{doc_id}.{ext}", self.folder / f"{doc_id}.gold.json"
        path.write_bytes(data)
        gold_path.write_text(json.dumps(gold, indent=1), encoding="utf-8")
        kinds = sorted({d["kind"] for d in gold["documents"]})
        self.entries.append(
            {
                "id": doc_id,
                "path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "split": self.split,
                "gold": gold_path.relative_to(ROOT).as_posix(),
                "license": LICENSE,
                "group": group,
                "type": kinds[0] if len(kinds) == 1 else "mixed",
                "degradations": meta.get("degradations", []),
                "layout": meta.get("layout", "familiar"),
            }
        )


def build(split: str, base: int) -> list[dict]:
    w = Writer(split)

    def seeds(group: int, n: int) -> range:
        return range(base + 1000 * group, base + 1000 * group + n)

    for s in seeds(0, 25):
        w.add(f"inv-pdf-{s}", "pdf", make_invoice(s).pdf, v0(invoice_gold(s), "invoice"),
              "invoice_text")  # fmt: skip
    for k, s in enumerate(seeds(1, 25)):
        damage = SCANS[k % len(SCANS)]
        gold = v0(invoice_gold(s), "invoice")
        w.add(f"inv-scan-{s}-{damage.name}", "pdf", scan(make_invoice(s).pdf, damage, s), gold,
              "invoice_scan", degradations=[damage.name])  # fmt: skip
    for s in seeds(2, 10):
        u = make_unseen_invoice(s)
        w.add(f"inv-unseen-{s}", "pdf", u.pdf, one("invoice", u.gold), "invoice_unseen_layout")
    for k, s in enumerate(seeds(3, 25)):
        scenario = PHOTOS[k % len(PHOTOS)]
        w.add(f"rcp-photo-{s}-{scenario.name}", "jpg", photo_jpeg(s, scenario),
              v0(receipt_gold(s), "receipt"), "receipt_photo",
              degradations=[scenario.name])  # fmt: skip
    for k, s in enumerate(seeds(4, 20)):
        note, gold = credit(s, CREDIT_STYLES[k % len(CREDIT_STYLES)])
        w.add(f"crn-pdf-{s}-{note.style}", "pdf", note.pdf, gold, "credit_text")
    for k, s in enumerate(seeds(5, 10)):
        note, gold = credit(s)
        damage = SCANS[k % len(SCANS)]
        w.add(f"crn-scan-{s}-{damage.name}", "pdf", scan(note.pdf, damage, s), gold,
              "credit_scan", degradations=[damage.name])  # fmt: skip
    for k, s in enumerate(seeds(6, 20)):
        note, gold = delivery(s, with_total=k % 3 != 2)
        w.add(f"dln-pdf-{s}-{note.style}", "pdf", note.pdf, gold, "delivery_text")
    for k, s in enumerate(seeds(7, 10)):
        note, gold = delivery(s, with_total=True)
        damage = SCANS[k % len(SCANS)]
        w.add(f"dln-scan-{s}-{damage.name}", "pdf", scan(note.pdf, damage, s), gold,
              "delivery_scan", degradations=[damage.name])  # fmt: skip
    for k, s in enumerate(seeds(8, 15)):
        pages, markers = (2, 3)[k % 2], k % 3 != 1
        long = make_long_invoice(s, pages, markers)
        gold = one("invoice", long.gold[0]["fields"], pages=pages)
        if k < 12:
            w.add(f"long-pdf-{s}-{pages}p", "pdf", long.pdf, gold, "long_text")
        else:
            damage = SCANS[0]  # light enough to read every page
            w.add(f"long-scan-{s}-{pages}p", "pdf", scan(long.pdf, damage, s), gold, "long_scan",
                  degradations=[damage.name])  # fmt: skip
    rng = random.Random(base)
    kinds = ("invoice", "receipt", "credit_note", "delivery_note", "long")
    for s in seeds(9, 10):
        parts = [(rng.choice(kinds), s * 10 + j) for j in range(rng.randint(2, 4))]
        pdf, gold = batch(parts)
        w.add(f"batch-{s}", "pdf", pdf, gold, "batch")
    for k, s in enumerate(seeds(10, 10)):
        kind = list(OTHER_KINDS)[k % len(OTHER_KINDS)]
        w.add(f"other-{kind}-{s}", "pdf", make_other(s, kind), one("other", None), "look_alike")
    for k, s in enumerate(seeds(11, 10)):
        kind = HOSTILE_KINDS[k % len(HOSTILE_KINDS)]
        h = make_hostile(s, kind)
        w.add(f"hostile-{kind}-{s}", "pdf", h.pdf, one("invoice", h.gold), "hostile",
              degradations=[kind])  # fmt: skip
    if split == "test":
        makers = (
            (make_heldout_invoice, 7),
            (make_heldout_credit_note, 7),
            (make_heldout_delivery_note, 6),
        )
        s = base + 12_000
        for make, n in makers:
            for _ in range(n):
                h = make(s)
                w.add(f"heldout-{h.kind}-{s}", "pdf", h.pdf, h.gold, f"heldout_{h.kind}",
                      layout="heldout")  # fmt: skip
                s += 1
    return w.entries


def main() -> None:
    manifests = ROOT / "eval" / "manifests"
    for split, base in SPLITS.items():
        entries = build(split, base)
        path = manifests / f"bench-v1-{split}.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        print(f"{split}: {len(entries)} files -> {path.relative_to(ROOT)}")
    frozen = canonical_sha256(manifests / "bench-v1-test.jsonl")
    lines = [
        line
        for line in (manifests / "FROZEN").read_text(encoding="utf-8").splitlines()
        if not line.endswith("bench-v1-test.jsonl")
    ]
    lines.append(f"{frozen}  bench-v1-test.jsonl")
    (manifests / "FROZEN").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("test manifest frozen:", frozen)


if __name__ == "__main__":
    main()
