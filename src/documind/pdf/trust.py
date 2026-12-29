"""Can this PDF's text layer be trusted? Design: docs/TEXT_LAYER_TRUST_DESIGN.md (experiment E26).

A text layer is what a program reads; the rendered page is what a person sees. Text-layer PDFs
are the only documents accepted without a human, so before trusting the layer, three checks:

1. **Garbage** (`garbage_fraction`): words made of private-use, unassigned or control
   characters (a font without a usable character map). Too many, and the layer is not used:
   the page is read by OCR like a scan.
2. **Hidden words** (`visible`): a word with no ink under its box (invisible text, white text,
   text under a white box) is not on the page a person sees, so it is dropped before
   extraction.
3. **The values match the pixels** (`cross_check`): each word a field's value comes from is
   cropped from the rendered page and read by OCR. If no OCR engine reads what the layer says,
   the field goes to review (`text_layer_mismatch`). This catches an OCR layer over a scan that
   says something else, an image pasted over a value, and a character map that maps glyphs to
   other characters. Line-item amount, quantity and unit-price cells are checked too; a
   mismatch there sends the document to review (`line_items_text_layer_mismatch`).

**What counts as the same reading** (`same_reading`, audit F-02). Punctuation and spacing are
where OCR of a clean render differs harmlessly ("1,234.56" read as "1.234.56"), so they are
ignored, but not what changes a value: for an amount, its sign and how many digits follow its
last separator ("12340.0" is not the printed "1234.00", "-1,000.00" is not "1,000.00"); for a
date, its numbers ("10/2/2026" is not "1/02/2026"). Before version 2 everything but letters and
digits was dropped, so a text layer ten times the printed total passed.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from documind.domain.geometry import BBox

VERSION = "6"  # part of the settings hash: a new version checks stored PDFs again
MAX_GARBAGE = 0.2  # more than this fraction of garbage words: the layer is not used
MIN_CONTRAST = 12.0  # gray-level standard deviation in a word's box: below it, no ink
CHECKED_FIELDS = (
    "supplier_name",
    "document_number",
    "date",
    "due_date",
    "subtotal",
    "tax",
    "total",
    "amount_paid",
    # Stage 6.2: credit and delivery notes.
    "original_invoice_number",
    "order_reference",
    "total_quantity",
    "currency",  # audit F-02: a code ("EUR") is checked; a bare symbol normalises to nothing
)
AMOUNT_FIELDS = frozenset({"subtotal", "tax", "total", "amount_paid", "total_quantity"})
DATE_FIELDS = frozenset({"date", "due_date"})
ITEM_ROLES = ("amount", "quantity", "unit_price")  # line-item cells whose words are checked
PAD = 4  # pixels around a word's box in its crop


@dataclass(frozen=True)
class Crop:
    field: str
    text: str  # what the text layer says
    image: np.ndarray


@dataclass(frozen=True)
class Mismatch:
    field: str
    text_layer: str
    ocr: tuple[str, ...]  # what each engine read

    def to_dict(self) -> dict:
        return {"field": self.field, "text_layer": self.text_layer, "ocr": list(self.ocr)}


# Reads crops: one list of readings (one per engine asked) per crop.
Reader = Callable[[Sequence[Crop]], list[list[str]]]


def _garbage(word: str) -> bool:
    return "(cid:" in word or any(
        c == "�" or unicodedata.category(c) in ("Co", "Cn", "Cc", "Cs") for c in word
    )


def garbage_fraction(words: Sequence[str]) -> float:
    return sum(map(_garbage, words)) / len(words) if words else 0.0


def visible(gray: np.ndarray, box: BBox) -> bool:
    """Is anything drawn in this box of the rendered page? (Ink, not a blank area.)"""
    h, w = gray.shape
    x0, y0 = max(0, int(box.x0)), max(0, int(box.y0))
    x1, y1 = min(w, int(np.ceil(box.x1))), min(h, int(np.ceil(box.y1)))
    if x1 <= x0 or y1 <= y0:
        return False
    return float(gray[y0:y1, x0:x1].std()) >= MIN_CONTRAST


def crops_for(
    fields: dict, gray: np.ndarray, method: str | None = None, items: Sequence = ()
) -> list[Crop]:
    """One crop per value word of each checked field (`fields`: name -> extraction Field), and per
    amount, quantity or unit-price word of each line item (`items`, field "item:<line>:<role>");
    with `method`, only words read that way (a document whose pages mix a text layer and OCR
    checks only its text-layer words)."""
    h, w = gray.shape
    crops = []
    words = [
        (name, e)
        for name in CHECKED_FIELDS
        if (f := fields.get(name)) is not None and f.value is not None
        for e in f.evidence
        if e.role == "value"
    ] + [
        (f"item:{item.line_index}:{e.role}", e)
        for item in items
        for e in item.evidence
        if e.role in ITEM_ROLES
    ]
    for name, e in words:
        if method is not None and e.method != method:
            continue
        b = e.box
        x0, y0 = max(0, int(b.x0) - PAD), max(0, int(b.y0) - PAD)
        x1, y1 = min(w, int(np.ceil(b.x1)) + PAD), min(h, int(np.ceil(b.y1)) + PAD)
        if x1 > x0 and y1 > y0:
            crops.append(Crop(name, e.text, np.ascontiguousarray(gray[y0:y1, x0:x1])))
    return crops


def normalized(text: str) -> str:
    """Letters and digits only, upper case: punctuation and spacing are where OCR of a clean
    render differs harmlessly ("1,234.56" vs "1.234.56")."""
    return re.sub(r"[^0-9A-Z]", "", text.upper())


def _kind(field: str) -> str:
    role = field.rsplit(":", 1)[-1]  # "item:3:amount" -> "amount"
    if field in AMOUNT_FIELDS or role in ITEM_ROLES:
        return "amount"
    return "date" if field in DATE_FIELDS else "text"


def _negative(text: str) -> bool:
    t = text.strip()
    return bool(re.match(r"^[-\u2212(]", t) or re.search(r"[-\u2212)]$|CR$", t.upper()))


def _decimals(text: str) -> int:
    """Digits after the last separator ("1,234.56" -> 2, "12340.0" -> 1, "1234" -> 0)."""
    m = re.search(r"[.,](\d{1,3})\D*$", text)
    return len(m[1]) if m else 0


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def same_reading(field: str, layer: str, ocr: str) -> bool:
    """Does an engine's reading confirm the layer's text? (See the module docstring.)"""
    if normalized(layer) != normalized(ocr):
        return False
    kind = _kind(field)
    if kind == "amount":
        return _negative(layer) == _negative(ocr) and _decimals(layer) == _decimals(ocr)
    if kind == "date":
        return _numbers(layer) == _numbers(ocr)
    return True


def cross_check(crops: Sequence[Crop], read: Reader) -> list[Mismatch]:
    """Words whose value no engine reads in the pixels."""
    if not crops:
        return []
    mismatches = []
    for crop, readings in zip(crops, read(crops), strict=True):
        if normalized(crop.text) and not any(
            same_reading(crop.field, crop.text, r) for r in readings
        ):
            mismatches.append(Mismatch(crop.field, crop.text, tuple(readings)))
    return mismatches
