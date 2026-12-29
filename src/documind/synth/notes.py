"""Credit notes and delivery notes (Stage 6.2, experiment E31), as PDF bytes with their truth.

Fictional, reproducible per seed, in the invoice generator's fonts and suppliers. The variations
are the ones the extraction must handle, not decoration:
- credit notes: how the credit is printed (plain, "-1,234.56", "(1,234.56)", or "CR" after the
  total only), how the number and the original invoice are labelled;
- delivery notes: with or without a printed total quantity, how the order reference is labelled,
  a delivery address block beside the header's second column, quantities up to 1,200 (a
  thousands comma), a "Code" and a "Unit" column.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from documind.synth.invoice import FONTS, ITEMS, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, SUPPLIERS
from documind.synth.pdf import TextRun, money, write_pdf

CREDIT_STYLES = ("plain", "minus", "parens", "cr")
REASONS = ("Returned goods", "Damaged in transit", "Price correction", "Duplicate billing")
CUSTOMERS = (
    ("Harbour View Dental", "14 Quay Street", "Galway H91 X2Y3"),
    ("Riverside Primary School", "2 Mill Lane", "Kilkenny R95 K7P1"),
    ("Oakfield Veterinary Clinic", "88 Station Road", "Athlone N37 D4F6"),
    ("Westgate Studios", "Unit 5, Dock Road", "Limerick V94 E2H8"),
)
UNITS = ("pcs", "box", "pack", "roll")


@dataclass(frozen=True)
class Note:
    kind: str  # credit_note | delivery_note
    pdf: bytes
    gold: dict[str, str]  # field -> the value as the output prints it (money "1234.56", ISO dates)
    quantities: tuple[int, ...] = ()  # delivery notes: each row's quantity, in order
    style: str = ""


def _amount(value: Decimal, style: str) -> str:
    text = money(value)
    if style == "minus":
        return f"-{text}"
    if style == "parens":
        return f"({text})"
    return text


def make_credit_note(seed: int, style: str | None = None) -> Note:
    rng = random.Random(seed)
    style = style or CREDIT_STYLES[seed % len(CREDIT_STYLES)]
    font, size = rng.choice(FONTS), rng.choice((8.0, 9.0, 10.0, 11.0))
    line = size * 1.7
    runs: list[TextRun] = []

    def add(x: float, y: float, text: str, run_size: float = size) -> None:
        runs.append(TextRun(x, y, run_size, text))

    issued = dt.date(rng.randint(2023, 2026), rng.randint(1, 12), rng.randint(1, 28))
    number = f"CN-{issued.year}-{rng.randint(1, 9999):04d}"
    original = f"INV-{issued.year}-{rng.randint(1, 9999):04d}"
    number_label = rng.choice(("Credit Note No:", "Credit No:"))
    original_label = rng.choice(("Original invoice:", "Original invoice no:", "Against invoice:"))
    supplier = rng.choice(SUPPLIERS)

    add(50, 70, "CREDIT NOTE", run_size=size * 2.2)
    add(50, 110, supplier)
    add(330, 110, f"{number_label} {number}")
    add(330, 110 + line, f"Date: {issued:%d/%m/%Y}")
    add(330, 110 + 2 * line, f"{original_label} {original}")
    add(50, 110 + 4 * line, f"Reason: {rng.choice(REASONS)}")

    y = 220.0
    for x, header in ((50, "Description"), (300, "Qty"), (360, "Unit price"), (470, "Amount")):
        add(x, y, header)
    subtotal = Decimal("0.00")
    item_style = style if style in ("minus", "parens") else "plain"
    for description in rng.sample(ITEMS, rng.randint(1, 3)):
        y += line
        quantity = rng.randint(1, 9)
        unit = Decimal(rng.randint(150, 99_999)) / 100
        amount = unit * quantity
        subtotal += amount
        add(50, y, description)
        add(300, y, str(quantity))
        add(360, y, money(unit))
        add(470, y, _amount(amount, item_style))
    rate = rng.choice((9, 20, 23))
    tax = (subtotal * rate / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = subtotal + tax
    y += 2.5 * line
    add(360, y, "Subtotal")
    add(470, y, _amount(subtotal, item_style))
    add(360, y + line, f"VAT {rate}%")
    add(470, y + line, _amount(tax, item_style))
    add(360, y + 2 * line, "Total EUR", run_size=size + 1)
    total_text = _amount(total, item_style) + (" CR" if style == "cr" else "")
    add(470, y + 2 * line, total_text, run_size=size + 1)
    add(50, y + 5 * line, "This credit will be offset against your next invoice.")

    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "currency": "EUR",
        "subtotal": f"{subtotal:.2f}",
        "tax": f"{tax:.2f}",
        "total": f"{total:.2f}",
        "original_invoice_number": original,
    }
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return Note("credit_note", pdf, gold, style=style)


def make_delivery_note(seed: int, with_total: bool | None = None) -> Note:
    rng = random.Random(seed)
    with_total = with_total if with_total is not None else seed % 3 != 0
    font, size = rng.choice(FONTS), rng.choice((8.0, 9.0, 10.0, 11.0))
    line = size * 1.7
    runs: list[TextRun] = []

    def add(x: float, y: float, text: str, run_size: float = size) -> None:
        runs.append(TextRun(x, y, run_size, text))

    issued = dt.date(rng.randint(2023, 2026), rng.randint(1, 12), rng.randint(1, 28))
    number = f"DN-{issued.year}-{rng.randint(1, 9999):04d}"
    order = f"PO-{rng.randint(10000, 99999)}"
    order_label = rng.choice(("Order No:", "PO Number:", "Your order:"))
    number_label = rng.choice(("Delivery No:", "Delivery Note No:"))
    supplier = rng.choice(SUPPLIERS)
    customer = rng.choice(CUSTOMERS)

    add(50, 70, "DELIVERY NOTE", run_size=size * 2.2)
    add(50, 110, supplier)
    add(330, 110, f"{number_label} {number}")
    add(330, 110 + line, f"Date: {issued:%d/%m/%Y}")
    add(330, 110 + 2 * line, f"{order_label} {order}")
    add(50, 110 + 2 * line, "Deliver to:")
    for k, part in enumerate(customer):
        add(50, 110 + (3 + k) * line, part)

    y = 110 + 8 * line
    columns = ((50, "Code"), (130, "Description"), (400, "Qty"), (460, "Unit"))
    for x, header in columns:
        add(x, y, header)
    quantities = []
    for description in rng.sample(ITEMS, rng.randint(2, 6)):
        y += line
        quantity = rng.choice((rng.randint(1, 60), rng.randint(1, 60), rng.randint(100, 1200)))
        quantities.append(quantity)
        add(50, y, f"SKU-{rng.randint(1000, 9999)}")
        add(130, y, description)
        add(400, y, f"{quantity:,}")
        add(460, y, rng.choice(UNITS))
    if with_total:
        add(250, y + 2 * line, "Total quantity:")  # ends clear of the Qty column in Courier 11
        add(400, y + 2 * line, f"{sum(quantities):,}")
    add(50, y + 5 * line, "Goods received in good condition.")
    add(50, y + 7 * line, "Received by: ____________________")

    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "order_reference": order,
        "delivery_address": ", ".join(customer),
    }
    if with_total:
        gold["total_quantity"] = str(sum(quantities))
    pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    return Note(
        "delivery_note", pdf, gold, tuple(quantities), "total" if with_total else "no_total"
    )
