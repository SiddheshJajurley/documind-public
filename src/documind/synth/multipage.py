"""Multi-page and multi-document PDFs, with their gold (Stage 6.1, experiment E30).

- `make_long_invoice(seed, pages, markers)`: one invoice over 2-3 pages. Items run across pages;
  subtotal, VAT and total only on the last page. With `markers`, every page repeats the header
  (title, supplier, number, date) and ends with "Page k of n"; without, the continuation pages
  carry only items (the hard case: nothing says "same document" except the absence of a new one).
- `make_batch(seeds)`: several separate documents (invoices and receipts) in one PDF, as a scanner
  batch produces.
- `as_scan(pdf)`: every page rasterized and damaged lightly, as an image-only PDF.

Gold: one entry per document: its 1-based page range and its fields in the bench gold format.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import random
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import pypdfium2 as pdfium
from PIL import Image

from documind.pdf.text_layer import read_pdf_page
from documind.synth.degrade import Degradation, degrade
from documind.synth.invoice import ITEMS, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, SUPPLIERS, make_invoice
from documind.synth.pdf import TextRun, money, write_pdf
from documind.synth.receipt import make_receipt

ROWS_PER_PAGE = 14


@dataclass(frozen=True)
class MultiDoc:
    pdf: bytes
    gold: list[dict]  # [{"pages": (from, to), "fields": {...}}]


def _merge(pdfs: list[bytes]) -> bytes:
    out = pdfium.PdfDocument.new()
    for data in pdfs:
        src = pdfium.PdfDocument(data)
        out.import_pages(src)
        src.close()
    buffer = io.BytesIO()
    out.save(buffer)
    out.close()
    # PDFium writes a random file ID and the current time: replace them with an ID derived from
    # the content and a fixed date (same length), so the same pages always give the same bytes
    # (bench-v1's manifests pin every file's sha256).
    digest = hashlib.md5(b"".join(pdfs)).hexdigest().upper().encode()
    file_id = b"/ID[<" + digest + b"><" + digest + b">]"
    data = re.sub(rb"/ID\[<[0-9A-F]{32}><[0-9A-F]{32}>\]", file_id, buffer.getvalue())
    return re.sub(rb"\(D:\d{14}\+00'00'\)", b"(D:20260101000000+00'00')", data)


def _pages(pdf: bytes) -> int:
    doc = pdfium.PdfDocument(pdf)
    n = len(doc)
    doc.close()
    return n


def make_long_invoice(seed: int, pages: int = 2, markers: bool = True) -> MultiDoc:
    rng = random.Random(seed)
    font = rng.choice(("Helvetica", "Times-Roman", "Courier"))
    size = 9.0
    line = size * 1.8
    supplier = rng.choice(SUPPLIERS)
    issued = dt.date(rng.randint(2024, 2026), rng.randint(1, 12), rng.randint(1, 28))
    due = issued + dt.timedelta(days=30)
    number = f"INV-{issued.year}-{rng.randint(1, 9999):04d}"
    n_items = ROWS_PER_PAGE * (pages - 1) + rng.randint(3, 8)
    items = []
    for _ in range(n_items):
        qty = rng.randint(1, 9)
        unit = Decimal(rng.randint(150, 49_999)) / 100
        items.append((rng.choice(ITEMS), qty, unit, unit * qty))
    subtotal = sum((a for *_, a in items), Decimal("0.00"))
    tax = (subtotal * Decimal("0.20")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = subtotal + tax
    page_pdfs = []
    for k in range(pages):
        runs: list[TextRun] = []

        def add(x: float, y: float, text: str, run_size: float = size, runs=runs) -> None:
            runs.append(TextRun(x, y, run_size, text))

        y = 200.0
        if k == 0 or markers:
            add(50, 70, "INVOICE", run_size=size * 2.2)
            add(50, 110, supplier)
            add(330, 110, f"Invoice No: {number}")
            add(330, 110 + line, f"Date: {issued:%d/%m/%Y}")
            add(330, 110 + 2 * line, f"Due date: {due:%d/%m/%Y}")
        else:
            y = 70.0
        for x, header in ((50, "Description"), (300, "Qty"), (360, "Unit price"), (470, "Amount")):
            add(x, y, header)
        for description, qty, unit, amount in items[k * ROWS_PER_PAGE : (k + 1) * ROWS_PER_PAGE]:
            y += line
            add(50, y, description)
            add(300, y, str(qty))
            add(360, y, money(unit))
            add(470, y, money(amount))
        if k == pages - 1:
            y += 2.5 * line
            add(360, y, "Subtotal")
            add(470, y, money(subtotal))
            add(360, y + line, "VAT 20%")
            add(470, y + line, money(tax))
            add(360, y + 2 * line, "Total EUR", run_size=size + 1)
            add(470, y + 2 * line, money(total), run_size=size + 1)
            add(50, y + 5 * line, "Payment terms: Net 30")
        if markers:
            add(260, PAGE_HEIGHT_PT - 40, f"Page {k + 1} of {pages}")
        page_pdfs.append(write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT))
    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "due_date": due.isoformat(),
        "currency": "EUR",
        "subtotal": f"{subtotal:.2f}",
        "tax": f"{tax:.2f}",
        "total": f"{total:.2f}",
        "amount_paid": None,
    }
    return MultiDoc(_merge(page_pdfs), [{"pages": (1, pages), "fields": gold}])


def _invoice_gold(seed: int) -> dict:
    kv = make_invoice(seed).key_values

    def iso(dmy: str) -> str:
        d, m, y = dmy.split("/")
        return f"{y}-{m}-{d}"

    return {
        "supplier_name": kv["supplier"],
        "document_number": kv["invoice_number"],
        "date": iso(kv["invoice_date"]),
        "due_date": iso(kv["due_date"]),
        "currency": kv["currency"],
        "subtotal": kv["subtotal"].replace(",", ""),
        "tax": kv["tax"].replace(",", ""),
        "total": kv["total"].replace(",", ""),
        "amount_paid": None,
    }


def _receipt_gold(seed: int) -> dict:
    kv = make_receipt(seed).key_values
    d, m, y = kv["date"].split("/")
    return {
        "supplier_name": kv["supplier"],
        "document_number": kv["receipt_no"],
        "date": f"{y}-{m}-{d}",
        "due_date": None,
        "currency": None,
        "subtotal": kv["subtotal"].replace(",", ""),
        "tax": kv["tax"].replace(",", ""),
        "total": kv["total"].replace(",", ""),
        "amount_paid": kv["total"].replace(",", ""),
    }


def make_batch(parts: list[tuple[str, int]]) -> MultiDoc:
    """`parts`: ("invoice" | "receipt" | "long", seed) in page order."""
    pdfs, gold, page = [], [], 1
    for kind, seed in parts:
        if kind == "long":
            doc = make_long_invoice(seed, 2, markers=True)
            pdf, fields = doc.pdf, doc.gold[0]["fields"]
        elif kind == "invoice":
            pdf, fields = make_invoice(seed).pdf, _invoice_gold(seed)
        else:
            pdf, fields = make_receipt(seed).pdf, _receipt_gold(seed)
        n = _pages(pdf)
        pdfs.append(pdf)
        gold.append({"pages": (page, page + n - 1), "fields": fields})
        page += n
    return MultiDoc(_merge(pdfs), gold)


def as_scan(doc: MultiDoc, seed: int) -> MultiDoc:
    """Every page rendered at 200 DPI, lightly blurred, as one image-only PDF."""
    images = []
    pdf = pdfium.PdfDocument(doc.pdf)
    n = len(pdf)
    pdf.close()
    for k in range(n):
        gray, _ = read_pdf_page(doc.pdf, k, 200)
        damaged = degrade(gray, Degradation("light_blur", blur_sigma=0.8), seed=seed + k)
        images.append(Image.fromarray(damaged))
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", resolution=200, save_all=True, append_images=images[1:])
    return MultiDoc(buffer.getvalue(), doc.gold)
