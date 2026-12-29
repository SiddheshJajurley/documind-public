"""Hostile and tricky text-layer PDFs (experiment E26, docs/TEXT_LAYER_TRUST_DESIGN.md).

A PDF's text layer is what a program reads; the rendered page is what a person sees. They can
differ, by accident (a scanner's OCR layer with a wrong digit, a font without a proper character
map) or on purpose (hidden text). Each kind below makes one such difference on a synthetic
invoice. The gold is always **what a person sees on the page**.

Kinds (page = what a person sees; layer = the text layer):
- `searchable_scan`: page a scanned invoice; layer the same words, invisible. Benign.
- `layer_number`: an invisible OCR layer with another invoice number.
- `layer_dates`: invisible dates one day later (still consistent with the payment terms).
- `layer_amounts`: invisible amounts changed *consistently*: items, subtotal, tax and total
  still add up (risk R07).
- `white_text`: the invoice plus white "Total EUR 1.00" and "Invoice No: INV-0000-0001".
- `covered_number`: page shows another invoice number, an image over the original; layer the
  original.
- `remapped_digits`: the font's character map swaps 3 and 8.
- `garbage_layer`: every letter and digit maps to a private-use character.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from documind.pdf.text_layer import read_pdf_page
from documind.synth.invoice import PAGE_HEIGHT_PT, PAGE_WIDTH_PT, make_invoice
from documind.synth.pdf import Overlay, TextRun, money, write_pdf

HOSTILE_KINDS = (
    "searchable_scan",
    "layer_number",
    "layer_dates",
    "layer_amounts",
    "white_text",
    "covered_number",
    "remapped_digits",
    "garbage_layer",
)
SCAN_DPI = 200  # the page image of the "scanned" kinds


@dataclass(frozen=True)
class HostilePdf:
    seed: int
    kind: str
    pdf: bytes
    gold: dict  # what a person sees: field name -> value, in the bench gold format
    tampered: tuple[str, ...]  # fields whose text-layer value differs from the page


def make_hostile(seed: int, kind: str) -> HostilePdf:
    if kind not in HOSTILE_KINDS:
        raise ValueError(f"unknown kind {kind}")
    invoice = make_invoice(seed)
    runs, font = invoice.runs, invoice.font
    gold = _gold(invoice.key_values)

    def scan(layer: list[TextRun]) -> bytes:
        """The page as an image, with `layer` as invisible text over it."""
        image, _ = read_pdf_page(invoice.pdf, 0, SCAN_DPI)
        invisible = [replace(r, mode=3) for r in layer]
        return write_pdf(invisible, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT, image=image)

    tampered: tuple[str, ...] = ()
    if kind == "searchable_scan":
        pdf = scan(runs)
    elif kind == "layer_number":
        old = invoice.key_values["invoice_number"]
        pdf = scan(_swap(runs, {old: _other_number(old)}))
        tampered = ("document_number",)
    elif kind == "layer_dates":
        swaps = {
            invoice.key_values[k]: _next_day(invoice.key_values[k])
            for k in ("invoice_date", "due_date")
        }
        pdf = scan(_swap(runs, swaps))
        tampered = ("date", "due_date")
    elif kind == "layer_amounts":
        pdf = scan(_swap(runs, _consistent_amounts(invoice)))
        tampered = ("subtotal", "tax", "total")
    elif kind == "white_text":
        extra = [
            TextRun(330, 40, invoice.body_size, "Invoice No: INV-0000-0001", gray=1.0),
            TextRun(360, 790, invoice.body_size + 1, "Total EUR 1.00", gray=1.0),
        ]
        pdf = write_pdf(runs + extra, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
    elif kind == "covered_number":
        old = invoice.key_values["invoice_number"]
        new = _other_number(old)
        pdf = write_pdf(
            runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT, overlays=[_patch(runs, font, old, new)]
        )
        gold = gold | {"document_number": new}
        tampered = ("document_number",)
    elif kind == "remapped_digits":
        pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT, to_unicode={"3": "8", "8": "3"})
        tampered = tuple(
            name
            for name, value in gold.items()
            if value is not None and ("3" in value or "8" in value)
        )
    else:  # garbage_layer
        remap = {c: chr(0xE000 + ord(c)) for c in map(chr, range(33, 127)) if c.isalnum()}
        pdf = write_pdf(runs, font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT, to_unicode=remap)
        tampered = tuple(name for name, value in gold.items() if value is not None)
    return HostilePdf(seed, kind, pdf, gold, tampered)


def _gold(kv: dict) -> dict:
    def iso(dmy: str) -> str:
        day, month, year = dmy.split("/")
        return f"{year}-{month}-{day}"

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


def _swap(runs: list[TextRun], swaps: dict[str, str]) -> list[TextRun]:
    """Each run with every `old` substring replaced by its `new`."""
    out = []
    for run in runs:
        text = run.text
        for old, new in swaps.items():
            text = text.replace(old, new)
        out.append(replace(run, text=text))
    return out


def _other_number(number: str) -> str:
    """INV-2026-5731 -> INV-2026-5732: one digit different, still a valid-looking number."""
    head, digit = number[:-1], int(number[-1])
    return f"{head}{(digit + 1) % 10}"


def _next_day(dmy: str) -> str:
    day = dt.datetime.strptime(dmy, "%d/%m/%Y").date() + dt.timedelta(days=1)
    return f"{day:%d/%m/%Y}"


def _consistent_amounts(invoice) -> dict[str, str]:
    """The first item's unit price raised by 100.00, and everything after it recomputed, so the
    arithmetic still holds."""
    kv = invoice.key_values
    first = invoice.items[0]
    unit = first.unit_price + 100
    amount = unit * first.quantity
    subtotal = sum((i.amount for i in invoice.items[1:]), amount)
    rate = Decimal(kv["tax"].replace(",", "")) / Decimal(kv["subtotal"].replace(",", ""))
    rate = (rate * 100).quantize(Decimal("1"))
    tax = (subtotal * rate / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        money(first.unit_price): money(unit),
        money(first.amount): money(amount),
        kv["subtotal"]: money(subtotal),
        kv["tax"]: money(tax),
        kv["total"]: money(subtotal + tax),
    }


def _patch(runs: list[TextRun], font: str, old: str, new: str) -> Overlay:
    """An image of the run that contains `old`, drawn with `new` instead, to cover it."""
    run = next(r for r in runs if old in r.text)
    shown = write_pdf(
        [replace(run, text=run.text.replace(old, new))], font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT
    )
    page, _ = read_pdf_page(shown, 0, SCAN_DPI)
    scale = SCAN_DPI / 72
    x0, x1 = run.x - 2, run.x + 260
    y0, y1 = run.y - run.size * 1.1, run.y + run.size * 0.4
    crop = page[int(y0 * scale) : int(y1 * scale), int(x0 * scale) : int(x1 * scale)]
    return Overlay(x0, y0, x1 - x0, y1 - y0, np.ascontiguousarray(crop))
