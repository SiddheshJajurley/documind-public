"""An invoice layout the label rules have never seen (Stage 3.4, experiment E06b).

The rules were written and tuned on `synth.invoice` and `synth.receipt`. This layout keeps the
same kind of content (supplier, number, dates, items, VAT) but uses wording outside the rules'
label vocabulary and different positions:

| Field | Here | Rules know |
|---|---|---|
| document number | "Ref. no." | "Invoice No", "Bill No"... |
| date | "Issued" (with a month name) | "Date", "Invoice date" |
| due date | "Settle before" | "Due date", "Pay by" |
| subtotal | "Net amount" | "Subtotal" |
| tax | "VAT 20%" (known) | |
| total | "Amount due" | "Total", "Grand total"... |
| currency | "GBP", in the column header | |

The supplier is top right in a smaller font, the totals block sits on the left. The gold values
are what is printed, in the bench gold format.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from documind.synth.invoice import ITEMS, SUPPLIERS
from documind.synth.pdf import TextRun, money, write_pdf

WIDTH, HEIGHT = 595.0, 842.0
FONTS = ("Helvetica", "Times-Roman", "Courier")


@dataclass(frozen=True)
class UnseenInvoice:
    seed: int
    pdf: bytes
    gold: dict


def make_unseen_invoice(seed: int) -> UnseenInvoice:
    rng = random.Random(seed)
    font = rng.choice(FONTS)
    size = rng.choice((9.0, 10.0))
    line = size * 1.8
    runs: list[TextRun] = []

    def add(x: float, y: float, text: str, run_size: float = size) -> None:
        runs.append(TextRun(x, y, run_size, text))

    issued = dt.date(rng.randint(2024, 2026), rng.randint(1, 12), rng.randint(1, 28))
    due = issued + dt.timedelta(days=rng.choice((10, 21, 28)))
    number = f"{rng.choice('ABCDEFGHJK')}{rng.randint(10, 99)}-{rng.randint(1000, 99999)}"
    supplier = rng.choice(SUPPLIERS)

    add(50, 60, "INVOICE", run_size=size * 2.4)
    add(360, 55, supplier, run_size=size - 1)
    add(360, 55 + line, f"{rng.randint(1, 99)} Market Street")
    add(50, 120, f"Ref. no. {number}")
    add(50, 120 + line, f"Issued {issued.day} {issued:%B %Y}")
    add(50, 120 + 2 * line, f"Settle before {due.day} {due:%B %Y}")

    y = 230.0
    for x, header in ((50, "Service"), (330, "Hours"), (400, "Rate"), (480, "GBP")):
        add(x, y, header)
    net = Decimal("0.00")
    for description in rng.sample(ITEMS, rng.randint(2, 5)):
        y += line
        hours = rng.randint(1, 12)
        rate = Decimal(rng.randint(2_000, 25_000)) / 100
        amount = rate * hours
        net += amount
        add(50, y, description)
        add(330, y, str(hours))
        add(400, y, money(rate))
        add(480, y, money(amount))

    vat = (net * Decimal("0.20")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    due_amount = net + vat
    y += 3 * line
    add(50, y, "Net amount")
    add(170, y, money(net))
    add(50, y + line, "VAT 20%")
    add(170, y + line, money(vat))
    add(50, y + 2 * line, "Amount due", run_size=size + 1)
    add(170, y + 2 * line, money(due_amount), run_size=size + 1)
    add(50, y + 5 * line, "Please quote the reference with your payment.")

    gold = {
        "supplier_name": supplier,
        "document_number": number,
        "date": issued.isoformat(),
        "due_date": due.isoformat(),
        "currency": "GBP",
        "subtotal": f"{net:.2f}",
        "tax": f"{vat:.2f}",
        "total": f"{due_amount:.2f}",
        "amount_paid": None,
    }
    return UnseenInvoice(seed, write_pdf(runs, font, WIDTH, HEIGHT), gold)
