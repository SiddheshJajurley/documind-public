"""Item names: trim what is not part of the name at its edges (docs/NAME_EDGES_DESIGN.md).

OCR leaves stray marks and pieces of other columns at the edges of an item name: "| Dish soap",
"Toothpaste 26 20.69", "Orange juice 1L -". Real names also use symbols and numbers there
("[RICHE] WHITE", "PAKET DOSIRAK 3"), so a piece is trimmed only on evidence, learned by
scripts/build_name_edges.py (lexicon/name_edges.json):
1. a **column gap**: the name is split where two words are more than G character widths apart,
   and the part with the most letters is kept;
2. a **mark** (no letter or digit) at an edge is dropped when only some OCR views saw it
   (agreement below A) or when real names never use its symbol at that edge;
3. a symbol **glued** to the name's first or last word ("�Pasta") is removed when real names
   never use it at that edge.
A leading whole number before the name ("1 TRUFFLE CREAM") is the row's quantity when the row
has none and arithmetic allows it: 1, or a number that times the printed unit price gives the
amount. Only words read by OCR are trimmed: a PDF text layer is exact.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path

from documind.extraction.tokens import Token

PATH = Path(__file__).parents[1] / "lexicon" / "name_edges.json"
NOTE = "name_trimmed"
QUANTITY_NOTE = "quantity_from_name"
LEADING_QUANTITY = re.compile(r"\d{1,2}")


@dataclass(frozen=True)
class EdgeModel:
    gap: float  # G, in character widths
    agreement: float  # A
    start_symbols: frozenset[str]
    end_symbols: frozenset[str]


@cache
def model() -> EdgeModel | None:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return EdgeModel(
        data["gap"], data["agreement"], frozenset(data["start_symbols"]),
        frozenset(data["end_symbols"]),
    )  # fmt: skip


def _letters(token: Token) -> int:
    return sum(c.isalpha() for c in token.text)


def char_width(tokens: Sequence[Token]) -> float:
    chars = sum(len(t.text) for t in tokens)
    return sum(t.box.width for t in tokens) / chars if chars else 0.0


def segments(tokens: Sequence[Token], gap: float) -> list[list[Token]]:
    """The words split where two neighbours are more than `gap` character widths apart."""
    width = char_width(tokens)
    out = [[tokens[0]]]
    for a, b in zip(tokens, tokens[1:], strict=False):
        if width and (b.box.x0 - a.box.x1) / width > gap:
            out.append([])
        out[-1].append(b)
    return out


def _mark(token: Token) -> bool:
    return not any(c.isalnum() for c in token.text)


def _foreign(text: str, allowed: frozenset[str]) -> bool:
    return any(c not in allowed for c in text if not c.isalnum() and not c.isspace())


def trim(tokens: Sequence[Token]) -> tuple[list[Token], set[str]]:
    """The name's words and the ids of the words left out (rules 1 and 2). Glued symbols are
    removed later (`unglued`), after word correction: the "!" of "500m!" is an "l" to the
    corrector, not a stray mark."""
    m = model()
    if m is None or not tokens or tokens[0].method == "text_layer":
        return list(tokens), set()
    parts = segments(tokens, m.gap)
    # The part with the most letters, each weighted by how surely the OCR read it: a stray word
    # only some views saw ("SERIES" beside "Eggs x12") weighs less. First of equals.
    kept = max(parts, key=lambda p: sum(_letters(t) * t.agreement for t in p))
    while (
        kept
        and _mark(kept[0])
        and (kept[0].agreement < m.agreement or _foreign(kept[0].text, m.start_symbols))
    ):
        kept = kept[1:]
    while (
        kept
        and _mark(kept[-1])
        and (kept[-1].agreement < m.agreement or _foreign(kept[-1].text, m.end_symbols))
    ):
        kept = kept[:-1]
    if not kept:
        return list(tokens), set()
    ids = {t.id for t in kept}
    return kept, {t.id for t in tokens if t.id not in ids}


def unglued(text: str) -> str:
    """Rule 3: a symbol glued to the name's first or last word that real names never use at
    that edge ("�Pasta" -> "Pasta")."""
    m = model()
    if m is None:
        return text
    first = re.match(r"[^\w\s]+", text)
    if first and _foreign(first[0], m.start_symbols) and len(text) > len(first[0]):
        text = text[len(first[0]) :]
    last = re.search(r"[^\w\s]+$", text)
    if last and _foreign(last[0], m.end_symbols) and len(text) > len(last[0]):
        text = text[: -len(last[0])]
    return text


def leading_quantity(
    kept: Sequence[Token], quantity, unit_price: Decimal | None, amount: Decimal | None
) -> int | None:
    """A whole number before the name that is the row's quantity: the row has none, a word
    with letters follows, and it is 1 or times the printed unit price gives the amount."""
    if quantity is not None or len(kept) < 2 or not LEADING_QUANTITY.fullmatch(kept[0].text):
        return None
    if kept[0].method == "text_layer":
        return None  # a text layer is exact: its rows are read as printed
    if _letters(kept[1]) < 2:
        return None
    q = int(kept[0].text)
    if q == 1 or (unit_price is not None and amount is not None and q * unit_price == amount):
        return q
    return None
