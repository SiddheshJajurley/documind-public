"""Generate long, narrow, fictional till receipts (80 mm thermal-paper width) as PDF bytes."""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from documind.synth.pdf import TextRun, TrueItem, money, write_pdf

RECEIPT_WIDTH_PT = 226.0  # 80 mm
STORES = ("Corner Grocer", "Daily Fresh Market", "Hilltop Pharmacy", "Riverside Hardware")
STREETS = ("12 High Street", "4 Mill Lane", "88 Station Road", "7 Market Square")
PRODUCTS = (
    "Milk 1L",
    "Wholemeal bread",
    "Eggs x12",
    "Bananas",
    "Coffee beans 250g",
    "Olive oil 500ml",
    "Pasta 500g",
    "Tomatoes",
    "Cheddar 200g",
    "Apples",
    "Rice 1kg",
    "Greek yogurt",
    "Orange juice 1L",
    "Tea bags x80",
    "Butter 250g",
    "Chicken breast",
    "Paper towels",
    "Dish soap",
    "Toothpaste",
    "Batteries AA x4",
    "Light bulb LED",
    "Screws M4 x50",
    "Hand cream",
    "Plasters x20",
    "Oat biscuits",
    "Mineral water 6x",
    "Garden gloves",
)


@dataclass(frozen=True)
class SyntheticReceipt:
    seed: int
    font: str
    width_pt: float
    height_pt: float
    runs: list[TextRun]
    key_values: dict[str, str] = field(default_factory=dict)
    pdf: bytes = b""
    items: tuple[TrueItem, ...] = ()  # ground truth for line-item scoring


def make_receipt(
    seed: int, n_items: int | None = None, inline_quantities: bool = False
) -> SyntheticReceipt:
    """`inline_quantities`: the second layout. A quantity is printed on the item's own line,
    just before the amount ("Bananas    2 x 1.20    2.40"), instead of on a line below. The
    random draws are the same, so both layouts of one seed have the same items and totals."""
    rng = random.Random(seed)
    font = rng.choice(("Courier", "Helvetica"))
    size = rng.choice((7.0, 8.0, 9.0))
    line = size * 1.5
    n = n_items if n_items is not None else rng.randint(12, 24)
    runs: list[TextRun] = []
    y = 30.0

    def add(x: float, text: str, run_size: float = size, advance: bool = True) -> None:
        nonlocal y
        runs.append(TextRun(x, y, run_size, text))
        if advance:
            y += line

    when = dt.datetime(
        2026, rng.randint(1, 12), rng.randint(1, 28), rng.randint(8, 20), rng.randint(0, 59)
    )
    receipt_no = f"{rng.randint(1, 99):04d}-{rng.randint(1, 999):03d}"
    store = rng.choice(STORES)
    add(14, store, run_size=size * 1.5)
    y += 0.5 * line
    add(14, rng.choice(STREETS))
    add(14, f"Date: {when:%d/%m/%Y} {when:%H:%M}")
    add(14, f"Receipt: {receipt_no}")
    y += line

    subtotal = Decimal("0.00")
    items: list[TrueItem] = []
    # Long receipts repeat products, as real ones do (edge case LONG-05): every product once,
    # then repeats chosen at random.
    products = rng.sample(PRODUCTS, min(n, len(PRODUCTS)))
    products += rng.choices(PRODUCTS, k=n - len(products))
    for product in products:
        quantity = rng.choice((1, 1, 1, 2, 3))
        unit = Decimal(rng.randint(35, 2_499)) / 100
        amount = unit * quantity
        subtotal += amount
        items.append(TrueItem(product, quantity, unit, amount))
        add(14, product, advance=False)
        inline = (
            _inline_place(product, quantity, unit, font, size, seed) if inline_quantities else None
        )
        if quantity > 1 and inline is not None:
            add(inline[0], inline[1], advance=False)
        add(160, money(amount))
        if quantity > 1 and inline is None:
            # The first layout, or no room on the item's line: the quantity goes below it.
            add(26, f"{quantity} x {money(unit)}")

    rate = rng.choice((5, 9, 20))
    tax = (subtotal * rate / (100 + rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    y += line
    add(14, "SUBTOTAL", advance=False)
    add(160, money(subtotal))
    add(14, f"incl. VAT {rate}%", advance=False)
    add(160, money(tax))
    add(14, "TOTAL", run_size=size * 1.3, advance=False)
    add(150, money(subtotal), run_size=size * 1.3)
    y += 0.5 * line
    add(14, "Paid by card", advance=False)
    add(160, money(subtotal))
    y += line
    add(14, "Thank you for shopping with us")

    key_values = {
        "supplier": store,
        "receipt_no": receipt_no,
        "date": f"{when:%d/%m/%Y}",
        "subtotal": money(subtotal),
        "tax": money(tax),
        "total": money(subtotal),  # prices include VAT, so the total equals the subtotal
    }
    height = y + 20
    pdf = write_pdf(runs, font, RECEIPT_WIDTH_PT, height)
    return SyntheticReceipt(
        seed, font, RECEIPT_WIDTH_PT, height, runs, key_values, pdf, tuple(items)
    )


INLINE_FORMATS = ("{q} x {u}", "{q}x{u}", "{q} @ {u}")
AMOUNT_X = 160.0


def _char_width(font: str, size: float) -> float:
    return size * (0.6 if font == "Courier" else 0.52)  # Courier is monospaced at 0.6 em


def _inline_place(
    product: str, quantity: int, unit: Decimal, font: str, size: float, seed: int
) -> tuple[float, str] | None:
    """Where the quantity goes on the item's own line: right-aligned just before the amount,
    never over the product name or the amount. The seed's format first, then the compact
    "2x1.20"; None if neither fits (a long name), as a real receipt would wrap it."""
    cw = _char_width(font, size)
    product_end = 14 + len(product) * cw
    for fmt in (INLINE_FORMATS[seed % len(INLINE_FORMATS)], "{q}x{u}"):
        text = fmt.format(q=quantity, u=money(unit))
        x = AMOUNT_X - 2 * cw - len(text) * cw
        if x >= product_end + 1.5 * cw:
            return x, text
    return None
