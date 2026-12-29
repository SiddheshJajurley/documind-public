"""Generate simple, fictional digital invoices as PDF bytes.

Each seed gives a different but reproducible invoice: font family, font size, supplier,
numbers and line items. Quantities are single digits on purpose: isolated one-character
tokens are an OCR edge case (Tesseract dropped two of them in the Phase 0 spike).
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from documind.synth.pdf import TextRun, TrueItem, money, write_pdf

PAGE_WIDTH_PT = 595.0  # A4
PAGE_HEIGHT_PT = 842.0

FONTS = ("Helvetica", "Times-Roman", "Courier")  # three of the PDF standard fonts
SUPPLIERS = (
    "ACME Office Supplies Ltd",
    "Northwind Paper Co",
    "Bluebird Stationers",
    "Contoso Print Services",
    "Fabrikam Furniture Ltd",
)
ITEMS = (
    "A4 copy paper, box of 5 reams",
    "Toner cartridge TN-2420",
    "Ergonomic mesh office chair",
    "Whiteboard markers, pack of 12",
    "Desk lamp LED 8W",
    "Archive boxes, set of 10",
    "Laser printer service visit",
    "USB-C docking station",
)


@dataclass(frozen=True)
class SyntheticInvoice:
    seed: int
    font: str
    body_size: float
    runs: list[TextRun]
    key_values: dict[str, str] = field(default_factory=dict)
    pdf: bytes = b""
    items: tuple[TrueItem, ...] = ()  # ground truth for line-item scoring


def make_invoice(seed: int) -> SyntheticInvoice:
    rng = random.Random(seed)
    font = rng.choice(FONTS)
    size = rng.choice((8.0, 9.0, 10.0, 11.0))
    line = size * 1.7
    runs: list[TextRun] = []

    def add(x: float, y: float, text: str, run_size: float = size) -> None:
        runs.append(TextRun(x, y, run_size, text))

    issued = dt.date(rng.randint(2023, 2026), rng.randint(1, 12), rng.randint(1, 28))
    net_days = rng.choice((14, 30, 45))
    due = issued + dt.timedelta(days=net_days)
    invoice_number = f"INV-{issued.year}-{rng.randint(1, 9999):04d}"

    add(50, 70, "INVOICE", run_size=size * 2.2)
    supplier = rng.choice(SUPPLIERS)
    add(50, 110, supplier)
    add(330, 110, f"Invoice No: {invoice_number}")
    add(330, 110 + line, f"Date: {issued:%d/%m/%Y}")
    add(330, 110 + 2 * line, f"Due date: {due:%d/%m/%Y}")

    y = 200.0
    for x, header in ((50, "Description"), (300, "Qty"), (360, "Unit price"), (470, "Amount")):
        add(x, y, header)
    subtotal = Decimal("0.00")
    items: list[TrueItem] = []
    for description in rng.sample(ITEMS, rng.randint(2, 6)):
        y += line
        quantity = rng.randint(1, 9)
        unit = Decimal(rng.randint(150, 99_999)) / 100
        amount = unit * quantity
        subtotal += amount
        items.append(TrueItem(description, quantity, unit, amount))
        add(50, y, description)
        add(300, y, str(quantity))
        add(360, y, money(unit))
        add(470, y, money(amount))

    rate = rng.choice((9, 20, 23))
    tax = (subtotal * rate / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = subtotal + tax
    y += 2.5 * line
    add(360, y, "Subtotal")
    add(470, y, money(subtotal))
    add(360, y + line, f"VAT {rate}%")
    add(470, y + line, money(tax))
    add(360, y + 2 * line, "Total EUR", run_size=size + 1)
    add(470, y + 2 * line, money(total), run_size=size + 1)
    add(50, y + 5 * line, f"Payment terms: Net {net_days}")

    key_values = {
        "supplier": supplier,
        "currency": "EUR",
        "invoice_number": invoice_number,
        "invoice_date": f"{issued:%d/%m/%Y}",
        "due_date": f"{due:%d/%m/%Y}",
        "subtotal": money(subtotal),
        "tax": money(tax),
        "total": money(total),
    }
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return SyntheticInvoice(seed, font, size, runs, key_values, pdf, tuple(items))
