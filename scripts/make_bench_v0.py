"""Generate bench-v0 (synthetic part): documents and gold labels into var/bench-v0/ (never
committed), and the manifests into eval/manifests/.

    python scripts/make_bench_v0.py

Per split, three groups of 20 (docs/PHASE1_COMPLETION_DESIGN.md, section 3):
- invoice PDFs with a text layer;
- invoice scans: image-only PDFs of the *same* invoices, with one of four damage types, so a
  source invoice and its scan share a group and a split;
- receipt photos (JPEG): clear, 900 px far, folded, upside down.

Seeds: dev 1000-1019, test 5000-5019. Neither overlaps the seeds the rules were tuned on in
E15-E20 (100-109, 300-307). Deterministic: running it twice gives byte-identical files, so the
sha256 in the manifests stays valid. The test manifest's sha256 goes to eval/manifests/FROZEN.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import time
from pathlib import Path

import cv2
from PIL import Image

from documind.evaluation.manifests import canonical_sha256
from documind.pdf.text_layer import read_pdf_page
from documind.synth.degrade import Degradation, degrade
from documind.synth.invoice import make_invoice
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt

ROOT = Path(__file__).resolve().parents[1]
SPLITS = {"dev": 1000, "test": 5000}
PER_GROUP = 20
SCAN_DPI = 200
SCANS = (
    Degradation("blur_2.0", blur_sigma=2.0),
    Degradation("lowres_100dpi", scale=0.5),
    Degradation("noise_jpeg", noise_sigma=20.0, jpeg_quality=35),
    Degradation("phone_like", blur_sigma=1.5, scale=0.6, noise_sigma=10.0, jpeg_quality=50),
)
PHOTOS = (
    PhotoConditions("A_clear", 1700),
    PhotoConditions("B_far_900px", 900),
    PhotoConditions("C_folded", 1650, folds=2, shading=0.2),
    PhotoConditions("D_upside_down", 1650, tilt_deg=180),
)
LICENSE = "synthetic (ours)"


def money(text: str | None) -> str | None:
    return None if text is None else text.replace(",", "")


def iso(dmy: str | None) -> str | None:
    if dmy is None:
        return None
    day, month, year = dmy.split("/")
    return f"{year}-{month}-{day}"


def invoice_gold(seed: int) -> dict:
    invoice = make_invoice(seed)
    kv = invoice.key_values
    return {
        "fields": {
            "supplier_name": kv["supplier"],
            "document_number": kv["invoice_number"],
            "date": iso(kv["invoice_date"]),
            "due_date": iso(kv["due_date"]),
            "currency": kv["currency"],
            "subtotal": money(kv["subtotal"]),
            "tax": money(kv["tax"]),
            "total": money(kv["total"]),
            "amount_paid": None,
        },
        "line_items": [_item(i) for i in invoice.items],
    }


def receipt_gold(seed: int) -> dict:
    receipt = make_receipt(seed)
    kv = receipt.key_values
    return {
        "fields": {
            "supplier_name": kv["supplier"],
            "document_number": kv["receipt_no"],
            "date": iso(kv["date"]),
            "due_date": None,
            "currency": None,  # the receipts print no currency
            "subtotal": money(kv["subtotal"]),
            "tax": money(kv["tax"]),
            "total": money(kv["total"]),
            "amount_paid": money(kv["total"]),  # "Paid by card" prints the total
        },
        "line_items": [_item(i) for i in receipt.items],
    }


def _item(item) -> dict:
    return {
        "description": item.description,
        "quantity": item.quantity,
        "unit_price": f"{item.unit_price:.2f}",
        "amount": f"{item.amount:.2f}",
    }


def scan_pdf(seed: int, damage: Degradation) -> bytes:
    gray, _ = read_pdf_page(make_invoice(seed).pdf, 0, SCAN_DPI)
    damaged = degrade(gray, damage, seed=seed)
    buffer = io.BytesIO()
    # The damaged image keeps the page's physical size: its resolution scales with the image.
    resolution = SCAN_DPI * damaged.shape[1] / gray.shape[1]
    # A fixed date: Pillow otherwise stamps the current time, which would change the sha256.
    fixed = time.gmtime(1767225600)  # 2026-01-01 00:00 UTC
    Image.fromarray(damaged).save(
        buffer, format="PDF", resolution=resolution, creationDate=fixed, modDate=fixed
    )
    return buffer.getvalue()


def photo_jpeg(seed: int, scenario: PhotoConditions) -> bytes:
    rng = random.Random(seed)
    conditions = PhotoConditions(
        **{f: getattr(scenario, f) for f in PhotoConditions.__dataclass_fields__}
        | {
            "tilt_deg": scenario.tilt_deg + rng.uniform(-8, 8),
            "perspective": scenario.perspective or rng.uniform(0.03, 0.10),
        }
    )
    gray, _ = read_pdf_page(make_receipt(seed).pdf, 0, 300)
    image = photograph(gray, conditions, seed=seed).image
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    return encoded.tobytes()


def write(split: str, doc_id: str, ext: str, data: bytes, gold: dict, **meta) -> dict:
    folder = ROOT / "var" / "bench-v0" / split
    folder.mkdir(parents=True, exist_ok=True)
    path, gold_path = folder / f"{doc_id}.{ext}", folder / f"{doc_id}.gold.json"
    path.write_bytes(data)
    gold_path.write_text(json.dumps(gold, indent=1), encoding="utf-8")
    return {
        "id": doc_id,
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "split": split,
        "gold": gold_path.relative_to(ROOT).as_posix(),
        "license": LICENSE,
        **meta,
    }


def main() -> None:
    manifests = ROOT / "eval" / "manifests"
    manifests.mkdir(parents=True, exist_ok=True)
    for split, base in SPLITS.items():
        entries = []
        for k in range(PER_GROUP):
            seed = base + k
            group = f"invoice-{seed}"
            gold = invoice_gold(seed)
            entries.append(
                write(split, f"inv-pdf-{seed}", "pdf", make_invoice(seed).pdf, gold,
                      group=group, type="invoice", degradations=[])
            )  # fmt: skip
            damage = SCANS[k % len(SCANS)]
            entries.append(
                write(split, f"inv-scan-{seed}-{damage.name}", "pdf", scan_pdf(seed, damage),
                      gold, group=group, type="invoice", degradations=[damage.name])
            )  # fmt: skip
            receipt_seed = seed + 100
            scenario = PHOTOS[k % len(PHOTOS)]
            entries.append(
                write(split, f"rcp-photo-{receipt_seed}-{scenario.name}", "jpg",
                      photo_jpeg(receipt_seed, scenario), receipt_gold(receipt_seed),
                      group=f"receipt-{receipt_seed}", type="receipt",
                      degradations=[scenario.name])
            )  # fmt: skip
        path = manifests / f"bench-v0-{split}.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        print(f"{split}: {len(entries)} documents -> {path.relative_to(ROOT)}")
    frozen = canonical_sha256(manifests / "bench-v0-test.jsonl")
    (manifests / "FROZEN").write_text(f"{frozen}  bench-v0-test.jsonl\n", encoding="utf-8")
    print("test manifest frozen:", frozen)


if __name__ == "__main__":
    main()
