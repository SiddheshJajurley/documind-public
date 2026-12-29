"""Held-out layouts for bench-v1's **test split only** (docs/BENCH_V1_DESIGN.md).

Every other generator was written next to the rules that read it. These were written before
bench-v1 was frozen and are **never run through the pipeline before the final test run**: the
gap between their scores and the familiar layouts' is how much of the accuracy is the rules
knowing our generators. Do not tune anything on them.

What differs from the familiar layouts, on purpose:
- invoice: "TAX INVOICE" at the top right, the supplier block at the left with an address,
  "Invoice #" / "Invoice date" / "Payment due" labels, dates printed "12 Mar 2026", columns
  Item | Description | Quantity | Price | Line total, the currency after the totals ("1,234.56
  EUR"), "Net total",
  "VAT (21%)" and "Total due";
- credit note: "CREDIT MEMO", "Memo no." and "Ref. invoice", credits printed "-123.45 EUR", a
  "Credit total";
- delivery note: "DISPATCH NOTE", the quantity column first ("Qty | Item code | Description"),
  "Customer PO" and "Ship to", a total printed as "Units shipped".
Truth (gold) is what the page prints, in the bench gold format.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from documind.synth.invoice import FONTS, ITEMS, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, SUPPLIERS
from documind.synth.pdf import TextRun, money, write_pdf

STREETS = ("4 Canal Walk", "17 Old Forge Road", "Unit 9, Northpoint Park", "52 Lime Street")
TOWNS = ("Cork T12 R2C4", "Sligo F91 Y8W2", "Waterford X91 K3D7", "Tralee V92 P6H1")
SHIP_TO = (
    ("Brightwater Cafe", "3 Pier Road", "Dun Laoghaire A96 T2F7"),
    ("Kingsbridge Library", "40 Bridge Street", "Ennis V95 N5R6"),
    ("Meadowlands Nursing Home", "Clonard Lane", "Navan C15 H4X9"),
)


@dataclass(frozen=True)
class HeldOut:
    kind: str  # invoice | credit_note | delivery_note
    pdf: bytes
    gold: dict  # {"kind", "fields", "line_items"}
    layout: str = "heldout"
    notes: tuple[str, ...] = field(default=())


def _start(seed: int):
    rng = random.Random(seed)
    font, size = rng.choice(FONTS), rng.choice((8.0, 9.0, 10.0))
    runs: list[TextRun] = []

    def add(x: float, y: float, text: str, run_size: float = size) -> None:
        runs.append(TextRun(x, y, run_size, text))

    return rng, font, size, size * 1.75, runs, add


def _date(rng: random.Random) -> dt.date:
    return dt.date(rng.randint(2024, 2026), rng.randint(1, 11), rng.randint(1, 28))


def _supplier_block(rng, add, line) -> str:
    supplier = rng.choice(SUPPLIERS)
    add(50, 60, supplier)
    add(50, 60 + line, rng.choice(STREETS))
    add(50, 60 + 2 * line, rng.choice(TOWNS))
    return supplier


def make_heldout_invoice(seed: int) -> HeldOut:
    rng, font, size, line, runs, add = _start(seed)
    supplier = _supplier_block(rng, add, line)
    add(390, 60, "TAX INVOICE", run_size=size * 2.0)
    issued = _date(rng)
    due = issued + dt.timedelta(days=rng.choice((15, 30)))
    number = f"{rng.randint(2024, 2026)}/{rng.randint(100, 999)}"
    add(390, 110, f"Invoice # {number}")
    add(390, 110 + line, f"Invoice date {issued.day} {issued:%b %Y}")
    add(390, 110 + 2 * line, f"Payment due {due.day} {due:%b %Y}")

    y = 220.0
    for x, header in ((50, "Item"), (95, "Description"), (330, "Quantity"), (400, "Price"),
                      (480, "Line total")):  # fmt: skip
        add(x, y, header)
    net, items = Decimal("0.00"), []
    for k, description in enumerate(rng.sample(ITEMS, rng.randint(2, 5)), start=1):
        y += line
        quantity = rng.randint(1, 20)
        price = Decimal(rng.randint(250, 60_000)) / 100
        amount = price * quantity
        net += amount
        items.append(_item(description, quantity, price, amount))
        add(50, y, str(k))
        add(95, y, description)
        add(330, y, str(quantity))
        add(400, y, money(price))
        add(480, y, money(amount))
    vat = (net * Decimal("0.21")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = net + vat
    y += 2.5 * line
    add(380, y, "Net total")
    add(480, y, f"{money(net)} EUR")
    add(380, y + line, "VAT (21%)")
    add(480, y + line, f"{money(vat)} EUR")
    add(380, y + 2 * line, "Total due", run_size=size + 1)
    add(480, y + 2 * line, f"{money(total)} EUR", run_size=size + 1)
    add(50, y + 5 * line, "Thank you for your business.")
    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "due_date": due.isoformat(),
        "currency": "EUR",
        "subtotal": f"{net:.2f}",
        "tax": f"{vat:.2f}",
        "total": f"{total:.2f}",
        "amount_paid": None,
    }
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return HeldOut("invoice", pdf, {"kind": "invoice", "fields": gold, "line_items": items})


def make_heldout_credit_note(seed: int) -> HeldOut:
    rng, font, size, line, runs, add = _start(seed)
    supplier = _supplier_block(rng, add, line)
    add(390, 60, "CREDIT MEMO", run_size=size * 2.0)
    issued = _date(rng)
    number = f"CM{rng.randint(10000, 99999)}"
    original = f"{issued.year}/{rng.randint(100, 999)}"
    add(390, 110, f"Memo no. {number}")
    add(390, 110 + line, f"Date {issued:%d.%m.%Y}")
    add(390, 110 + 2 * line, f"Ref. invoice {original}")

    y = 220.0
    for x, header in ((50, "Description"), (330, "Qty"), (400, "Price"), (480, "Credit")):
        add(x, y, header)
    net, items = Decimal("0.00"), []
    for description in rng.sample(ITEMS, rng.randint(1, 3)):
        y += line
        quantity = rng.randint(1, 5)
        price = Decimal(rng.randint(250, 30_000)) / 100
        amount = price * quantity
        net += amount
        items.append(_item(description, quantity, price, amount))
        add(50, y, description)
        add(330, y, str(quantity))
        add(400, y, money(price))
        add(480, y, f"-{money(amount)}")
    vat = (net * Decimal("0.21")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = net + vat
    y += 2.5 * line
    add(380, y, "Net")
    add(480, y, f"-{money(net)} EUR")
    add(380, y + line, "VAT 21%")
    add(480, y + line, f"-{money(vat)} EUR")
    add(380, y + 2 * line, "Credit total", run_size=size + 1)
    add(480, y + 2 * line, f"-{money(total)} EUR", run_size=size + 1)
    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "due_date": None,
        "currency": "EUR",
        "subtotal": f"{net:.2f}",
        "tax": f"{vat:.2f}",
        "total": f"{total:.2f}",
        "amount_paid": None,
        "original_invoice_number": original,
    }
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return HeldOut("credit_note", pdf, {"kind": "credit_note", "fields": gold, "line_items": items})


def make_heldout_delivery_note(seed: int) -> HeldOut:
    rng, font, size, line, runs, add = _start(seed)
    supplier = _supplier_block(rng, add, line)
    add(390, 60, "DISPATCH NOTE", run_size=size * 2.0)
    issued = _date(rng)
    number = f"DSP-{rng.randint(100000, 999999)}"
    order = f"{rng.choice('ABC')}{rng.randint(1000, 9999)}/{issued:%y}"
    customer = rng.choice(SHIP_TO)
    add(390, 110, f"Dispatch no {number}")
    add(390, 110 + line, f"Dispatched {issued:%d/%m/%Y}")
    add(390, 110 + 2 * line, f"Customer PO {order}")
    add(50, 140, "Ship to")
    for k, part in enumerate(customer, start=1):
        add(50, 140 + k * line, part)

    y = 140 + 6 * line
    for x, header in ((50, "Qty"), (100, "Item code"), (190, "Description")):
        add(x, y, header)
    quantities, items = [], []
    for description in rng.sample(ITEMS, rng.randint(2, 6)):
        y += line
        quantity = rng.choice((rng.randint(1, 40), rng.randint(1, 40), rng.randint(50, 600)))
        quantities.append(quantity)
        items.append({"description": description, "quantity": quantity, "unit_price": None,
                      "amount": None})  # fmt: skip
        add(50, y, str(quantity))
        add(100, y, f"{rng.choice('KLMN')}{rng.randint(100, 999)}")
        add(190, y, description)
    add(50, y + 2 * line, f"Units shipped: {sum(quantities)}")
    add(50, y + 5 * line, "Signature ____________   Date ________")
    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "due_date": None,
        "currency": None,
        "subtotal": None,
        "tax": None,
        "total": None,
        "amount_paid": None,
        "order_reference": order,
        "delivery_address": ", ".join(customer),
        "total_quantity": str(sum(quantities)),
    }
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return HeldOut(
        "delivery_note", pdf, {"kind": "delivery_note", "fields": gold, "line_items": items}
    )


def _item(description: str, quantity: int, price: Decimal, amount: Decimal) -> dict:
    return {
        "description": description,
        "quantity": quantity,
        "unit_price": f"{price:.2f}",
        "amount": f"{amount:.2f}",
    }
