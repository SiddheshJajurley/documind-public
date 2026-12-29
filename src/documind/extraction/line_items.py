"""Line items: description, quantity, unit price, amount, each row with its own checks. Rows are
never merged, even when identical (edge case LONG-05). Design: docs/LINE_ITEMS_DESIGN.md.

Where items are:
- below the table header (a line with at least two of Description / Qty / Unit price /
  Amount), or, without a header, below the last date or document-number line;
- above the first totals line (subtotal, total or tax label).

What an item row is: a line in that region, without a field label, with a description (a word
of two or more letters) and an amount. A line *between two item rows* that has a description
(a word of three or more letters) and something printed at the amounts' right edge, but no
readable amount, is still a row, with `amount=None` and the note `amount_unreadable`: the item
list is then known to be incomplete, instead of silently summing fewer rows. Lines before the
first or after the last item are headers, due dates and the like; short fragments elsewhere are
OCR noise. Neither is a row.

A following line shaped like "2 x 6.88" gives the quantity and unit price of the item above.
With a header, values are assigned to the Qty / Unit price / Amount columns by horizontal
position.

Row notes (they report; no value is changed):
- `decimal_point_from_gap`: the amount was read as two tokens, "592" and "96", a decimal point
  read as a space. The joined value is an interpretation, trusted only if arithmetic confirms
  it;
- `quantity_inferred`: the quantity was unreadable and amount / unit price is a whole number
  from 1 to 999, recorded as the quantity (inferred, never as read);
- `amount_not_multiple_of_unit_price`: the quantity was unreadable and amount / unit price is
  not a whole number: the amount or the unit price is probably misread ("25.30" for 525.30);
- `unexpected_currency_symbol`: this row's amount carries a currency sign that no other row
  has, as when a "5" is read as "$";
- `amount_no_decimal_point`: "1101" where the other rows print cents (11.01): probably a lost
  decimal point. The row is suspect; the photo re-read step may restore it;
- `quantity_on_item_line`: the quantity and unit price were printed on the item's own line
  ("Bananas 2 x 1.20  2.40") and confirmed by the row's amount;
- `quantity_line_repaired`: a garbled quantity line ("2 x.20:.50") was read leniently, and the
  one reading that multiplies to the item's amount was used (docs/QUANTITY_LINES_DESIGN.md);
- `quantity_line_unreadable`: a quantity line is there but no reading could be confirmed;
- `amount_reread` / `amount_chosen_by_sum`: the amount was re-read from the photo's amount
  column, and the voted reading added up, or the confirmed subtotal chose it between two
  readings (docs/ITEM_REREAD_DESIGN.md).

**Delivery notes** (Stage 6.2, `find_quantity_items`): goods and quantities, usually no amounts.
The table header needs a description and a quantity column ("Code" and "Unit" columns are
recognized too); rows run from the header to the "Total quantity" line (or the page's end), and
rows outside the first and last row with a quantity are dropped. A row whose quantity cell does
not read as a number keeps `quantity=None` with the note `quantity_unreadable`. Rules R-QTY-001
(each quantity a positive whole number) and R-QTY-002 (they add up to the printed total
quantity) decide whether the items are verified.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from documind.extraction import languages
from documind.extraction.labels import LabelMatch, normalize
from documind.extraction.model import Evidence, LineItem, ValidationResult
from documind.extraction.tokens import Line, Token
from documind.normalize.amounts import AMOUNT_LOCALE, WHOLE, parse_amount

HEADER_WORDS = {
    "description": "description",
    "item": "description",
    "items": "description",
    "qty": "quantity",
    "quantity": "quantity",
    "price": "unit_price",
    "rate": "unit_price",
    "unit": "unit_price",
    "amount": "amount",
    "total": "amount",
}


def header_word(token: Token) -> str | None:
    """The table column a heading word names, in the page's language."""
    language = languages.LANGUAGE.get()
    if language is not None:
        found = languages.HEADER_WORDS[language].get(languages.word(token))
        if found is not None:
            return found
    return HEADER_WORDS.get(normalize(token.text))


QTY_TIMES_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[xX×*@]\s*(\S+)")
INTEGER_PART = re.compile(r"\d{1,3}(?:,\d{3})+|\d+")
CENTS = re.compile(r"\d{2}")
CURRENCY_SIGNS = frozenset("$€£₹¥")
SUMMARY_FIELDS = frozenset(
    {"subtotal", "total", "tax", "amount_paid", "service_charge", "discount"}
)
HEADER_FIELDS = frozenset({"date", "due_date", "document_number"})
MAX_IMPLIED_QUANTITY = 999
AMOUNT_EDGE = 3.0  # an item row's last token ends this close to the amounts' right edge
MIN_COLUMN_ROWS = 3  # rows needed to locate the amount column's edge
LEADING_QUANTITY = re.compile(r"\s*(\d{1,2})(?=\D)")
INLINE_SIGN = re.compile(r"\d{1,2}\s*[xX×*@]")  # "2 x", "2x", "2 @": a quantity inside a row
INLINE_QUANTITY = True  # switch for experiment E23 (inline quantities on/off)
CENT = Decimal("0.01")
WORD_GAP = 2.0  # tokens closer than this many text heights belong to the same cell (Courier: 1.2)
UNREADABLE = "amount_unreadable"
NO_DECIMAL = "amount_no_decimal_point"  # "1101" on a receipt whose other amounts have cents
# Evidence roles of a row's words: description, amount, quantity, unit_price, quantity_line
# (a "2 x 6.88" line under the item); a word in no known column is "other".
ROLES = {c: c for c in ("description", "amount", "quantity", "unit_price")}
PAGE_LINE = re.compile(r"^\s*(page|seite)\s*\d{1,3}\s*(of|von|sur|/)\s*\d{1,3}\s*$", re.IGNORECASE)
# Amounts re-read from the image (pipeline.reread_items), noted on the row.
SOURCE_NOTES = {"reread": ("amount_reread",), "reread_by_sum": ("amount_chosen_by_sum",)}


def find_line_items(lines: Sequence[Line], matches: Sequence[LabelMatch]) -> list[LineItem]:
    labelled = {m.line.index for m in matches}
    summary = [m.line.index for m in matches if m.field in SUMMARY_FIELDS]
    end = min(summary) if summary else len(lines)
    header = next((ln for ln in lines[:end] if _header_columns(ln) is not None), None)
    if header is not None:
        start, columns = header.index + 1, _header_columns(header)
    else:
        heads = [m.line.index for m in matches if m.field in HEADER_FIELDS and m.line.index < end]
        start, columns = (max(heads) + 1 if heads else 0), None

    items: list[LineItem] = []
    sub_lines: dict[int, list[Line]] = {}  # item line index -> its quantity lines
    for line in lines[start:end]:
        # "2 x 6.88" alone is a quantity line, never an item row. A line with a word is an item,
        # however it starts: "2 x Bananas 2.40" was swallowed as a quantity line and vanished.
        if QTY_TIMES_PRICE.match(line.text) and not any(_is_word(t) for t in line.tokens):
            if items:
                sub_lines.setdefault(items[-1].line_index, []).append(line)
            continue
        if line.index in labelled:
            continue
        # A document over several pages repeats its table header on each page, and may print
        # "Page 1 of 2" between the items: neither is an item row (Stage 6.1). A repeated header
        # was read as an item without an amount, and the items could no longer be checked.
        if _header_columns(line) is not None or PAGE_LINE.search(line.text):
            continue
        item = _columns_item(line, columns) if columns else _plain_item(line)
        if item is not None:
            items.append(item)
        elif columns is None and items and any(ch.isdigit() for ch in line.text):
            # A line with numbers but no words, under an item: a quantity line whose "x" was
            # misread ("3) 12.38", "3 = 10.65"). Repaired only if the arithmetic confirms it.
            sub_lines.setdefault(items[-1].line_index, []).append(line)
    readable = [k for k, i in enumerate(items) if i.amount is not None]
    if not readable:
        return []
    items = items[readable[0] : readable[-1] + 1]
    by_index = {line.index: line for line in lines}
    right = {i.line_index: by_index[i.line_index].tokens[-1].box for i in items}
    edges = sorted(right[i.line_index].x1 for i in items if i.amount is not None)
    edge, height = edges[len(edges) // 2], _height([t for i in items for t in _row(i, by_index)])

    if columns is None and len(edges) >= MIN_COLUMN_ROWS:
        # A row whose number ends far left of the amount column is an indented sub-line of the
        # item above ("3 x 24.73" read as "Box 24073"), not an item: docs/QUANTITY_LINES_DESIGN.md.
        kept: list[LineItem] = []
        for i in items:
            if (
                kept
                and i.amount is not None
                and right[i.line_index].x1 < edge - AMOUNT_EDGE * height
            ):
                sub_lines.setdefault(kept[-1].line_index, []).append(by_index[i.line_index])
            else:
                kept.append(i)
        items = kept

    # An unreadable row must look like an item: a word of three or more letters, and its last
    # token ending where the (right-aligned) amounts end, within AMOUNT_EDGE text heights.
    # Shadow fragments ("as", "re") are noise, not rows: in E19 they blocked the sum check of
    # correct receipts.
    def is_row(i: LineItem) -> bool:
        if i.amount is not None:
            return True
        long_word = any(sum(ch.isalpha() for ch in w) >= 3 for w in i.description.split())
        return long_word and abs(right[i.line_index].x1 - edge) <= AMOUNT_EDGE * height

    items = [_attach(i, sub_lines.get(i.line_index, ())) for i in items if is_row(i)]
    return _check_rows(items)


def _attach(item: LineItem, sub_lines: Sequence[Line]) -> LineItem:
    """Attach an item's quantity lines. Each line's words become `quantity_line` evidence. A
    clean "2 x 6.88" gives quantity and unit price as read; a garbled one is repaired only when
    exactly one reading multiplies to the item's own amount (`_repair_quantity_line`)."""
    for line in sub_lines:
        item = replace(item, evidence=item.evidence + _evidence(line.tokens, "quantity_line"))
        if item.quantity is not None:
            continue
        m = QTY_TIMES_PRICE.fullmatch(line.text)
        unit = parse_amount(m[2]) if m else None
        # A unit price printed without its decimal point ("2 x 39" for 3.91) is a misreading:
        # it goes to the repair below, which checks it against the amount.
        if unit is not None and "no_decimal_separator" not in unit.notes:
            item = replace(item, quantity=Decimal(m[1].replace(",", ".")), unit_price=unit.value)
            continue
        repaired = _repair_quantity_line(line.text, item.amount)
        if repaired is None:
            item = replace(item, notes=item.notes + ("quantity_line_unreadable",))
        else:
            quantity, unit_price, inferred = repaired
            item = replace(
                item,
                quantity=quantity,
                unit_price=unit_price,
                quantity_inferred=inferred,
                notes=item.notes + ("quantity_line_repaired",),
            )
    return item


def _repair_quantity_line(
    text: str, amount: Decimal | None
) -> tuple[Decimal, Decimal, bool] | None:
    """Readings of a garbled quantity line, kept only if quantity x unit price = the item's
    amount, and only if exactly one reading fits. Returns (quantity, unit price, quantity
    inferred).

    - quantity: the leading whole number ("2 x.20:.50" -> 2), or, if unreadable ("Box"),
      amount / unit price when that is a whole number from 2 to 99;
    - unit price: the remaining digits with the last two as cents (".20:.50" -> 20.50), also with
      one inner digit removed, a decimal point read as a digit ("24073" -> 24.73,
      "9555" -> 9.55).
    """
    if amount is None:
        return None
    m = LEADING_QUANTITY.match(text)
    read_quantity = Decimal(m[1]) if m else None
    digits = re.sub(r"\D", "", text[m.end() :] if m else text)
    if len(digits) < 3:
        return None
    # A decimal point read as a digit: "24073" for 24.73, "9555" for 9.55 (photo-7315, Greek
    # yogurt "2x: 9555"). Any one inner digit may be that point; only an exact fit is kept.
    variants = {digits} | {digits[:k] + digits[k + 1 :] for k in range(1, len(digits) - 1)}
    fits = set()
    for d in variants:
        if len(d) < 3 or (d[0] == "0" and len(d) > 3):
            continue
        unit = Decimal(f"{int(d[:-2])}.{d[-2:]}")
        if unit == 0:
            continue
        if read_quantity is not None:
            if 1 <= read_quantity <= 99 and (read_quantity * unit).quantize(CENT) == amount:
                fits.add((read_quantity, unit, False))
        else:
            q = amount / unit
            if q == q.to_integral_value() and 2 <= q <= 99:
                fits.add((q.to_integral_value(), unit, True))
    return fits.pop() if len(fits) == 1 else None


def line_items_status(
    items: Sequence[LineItem], validation: Sequence[ValidationResult], quantities: bool = False
) -> str:
    """`verified` only when every row has an amount, the rows sum to the subtotal (R-ARITH-001
    passes) and no row check failed. Anything else found is `unverified`; nothing is `absent`.
    With `quantities` (delivery notes): every quantity a positive whole number (R-QTY-001) and
    their sum equal to the printed total quantity (R-QTY-002)."""
    if not items:
        return "absent"
    if quantities:
        passed = {r.rule for r in validation if r.outcome == "pass"}
        return "verified" if {"R-QTY-001", "R-QTY-002"} <= passed else "unverified"
    sums = any(r.rule == "R-ARITH-001" and r.outcome == "pass" for r in validation)
    row_failed = any(r.rule == "R-ARITH-003" and r.outcome == "fail" for r in validation)
    suspect = any(
        {UNREADABLE, NO_DECIMAL, "amount_not_multiple_of_unit_price"} & set(i.notes) for i in items
    )
    return "verified" if sums and not row_failed and not suspect else "unverified"


QUANTITY_HEADER_WORDS = {
    **{k: v for k, v in HEADER_WORDS.items() if v in ("description", "quantity")},
    "delivered": "quantity",
    "code": "code",
    "sku": "code",
    "unit": "unit",
    "uom": "unit",
}
# "12", "2.5", "1,200" (a thousands comma); "2,5" is ambiguous and stays unread.
QUANTITY = re.compile(r"\d{1,3}(?:,\d{3})+|\d{1,6}(?:\.\d{1,3})?")


def find_quantity_items(lines: Sequence[Line], matches: Sequence[LabelMatch]) -> list[LineItem]:
    """A delivery note's goods: description and quantity per row (see the module docstring)."""
    labelled = {m.line.index for m in matches}
    ends = [m.line.index for m in matches if m.field == "total_quantity"]
    end = min(ends) if ends else len(lines)
    header = next((ln for ln in lines[:end] if _quantity_columns(ln) is not None), None)
    if header is None:
        return []
    columns = _quantity_columns(header)
    items: list[LineItem] = []
    for line in lines[header.index + 1 : end]:
        if line.index in labelled or _quantity_columns(line) or PAGE_LINE.search(line.text):
            continue
        item = _quantity_row(line, columns)
        if item is not None:
            items.append(item)
    read = [k for k, i in enumerate(items) if i.quantity is not None]
    return items[read[0] : read[-1] + 1] if read else []


def _quantity_columns(line: Line) -> dict[str, tuple[float, float]] | None:
    columns: dict[str, tuple[float, float]] = {}
    for token in line.tokens:
        name = QUANTITY_HEADER_WORDS.get(normalize(token.text))
        if name and name not in columns:
            columns[name] = (token.box.x0, token.box.x1)
    return columns if {"description", "quantity"} <= set(columns) else None


def _quantity_row(line: Line, columns: dict[str, tuple[float, float]]) -> LineItem | None:
    """Each token to the nearest column; words closely following the description stay in it
    ("Whiteboard markers, pack of 12": the 12 is not the quantity)."""
    tokens, height = list(line.tokens), _height(list(line.tokens))
    cells: dict[str, list[Token]] = {}
    previous: tuple[str, Token] | None = None
    for token in tokens:
        name = min(columns, key=lambda c: _distance(token.box.center[0], columns[c]))
        if (
            previous
            and previous[0] == "description"
            and _gap(previous[1], token) <= WORD_GAP * height
        ):
            name = "description"
        cells.setdefault(name, []).append(token)
        previous = (name, token)
    description = cells.get("description", [])
    if not any(_is_word(t) for t in description):
        return None
    cell = cells.get("quantity", [])
    text = "".join(t.text for t in cell)
    quantity = Decimal(text.replace(",", "")) if QUANTITY.fullmatch(text) else None
    evidence = tuple(
        e for name, words in cells.items() for e in _evidence(words, ROLES.get(name, "other"))
    )
    return LineItem(
        line.index,
        _text(description),
        None,
        quantity,
        evidence=tuple(sorted(evidence, key=lambda e: e.box.x0)),
        notes=() if quantity is not None else ("quantity_unreadable",),
    )


def _plain_item(line: Line) -> LineItem | None:
    """No header: the amount is the last token, or the last two when split at the decimal
    point; the description is everything before it."""
    tokens = list(line.tokens)
    # Junk after the amount (a stray ".", a short noise mark "Ve") is not the amount: the row
    # "Bananas  54.96  Ve" lost its correctly read 54.96 (E19, C_faded_shadow 302).
    while len(tokens) > 1 and _trailing_junk(tokens[-1], tokens):
        tokens.pop()
    amount, used, notes = _read_amount(tokens[-2:]) if len(tokens) > 2 else (None, 0, ())
    if amount is None:
        amount, used, notes = _read_amount(tokens[-1:])
    description = tokens[:-used] if amount is not None else tokens
    if not any(_is_word(t) for t in description):
        return None
    rest = tokens[len(description) :]
    inline = _inline_quantity(description, amount)
    if inline is None:
        return LineItem(
            line.index,
            _text(description),
            amount,
            evidence=_evidence(description, "description") + _evidence(rest, "amount"),
            notes=notes if amount is not None else (UNREADABLE,),
        )
    quantity, unit_price, start, end = inline
    span, words = description[start:end], description[:start] + description[end:]
    return LineItem(
        line.index,
        _text(words),
        amount,
        quantity,
        unit_price,
        evidence=_evidence(words, "description")
        + _evidence(span[:1], "quantity")
        + _evidence(span[1:], "unit_price")
        + _evidence(rest, "amount"),
        notes=notes + ("quantity_on_item_line",),
    )


def _trailing_junk(token: Token, row: Sequence[Token]) -> bool:
    """A last token that is punctuation only, or short letters on a box well under the row's
    text height: noise, not an amount."""
    if not any(ch.isalnum() for ch in token.text):
        return True
    height = sorted(t.box.height for t in row)[len(row) // 2]
    has_digit = any(ch.isdigit() for ch in token.text)
    return not has_digit and len(token.text) <= 3 and token.box.height < 0.6 * height


def _inline_quantity(
    tokens: Sequence[Token], amount: Decimal | None
) -> tuple[Decimal, Decimal, int, int] | None:
    """A quantity printed on the item's own line: "Bananas 2 x 1.20  2.40", "2x1.20", "2 @ 1.20".
    Docs: INLINE_QUANTITY_AND_BLUR_DESIGN.md. Used only if quantity x unit price = the row's own
    amount exactly, with one reading fitting, and words remain for the description. So a pack
    size ("Eggs x12", "6x") never becomes a quantity: it does not multiply to the amount.
    Returns (quantity, unit price, span start, span end) over `tokens`."""
    if amount is None or not INLINE_QUANTITY:
        return None
    fits: dict[tuple[Decimal, Decimal], tuple[int, int]] = {}
    for start in range(len(tokens)):
        for end in range(start + 1, min(len(tokens), start + 3) + 1):
            span = tokens[start:end]
            text = " ".join(t.text for t in span)
            if not INLINE_SIGN.match(text) or any(_is_word(t) for t in span):
                continue
            if not any(_is_word(t) for t in tokens[:start] + tokens[end:]):
                continue  # nothing would be left to describe the item
            repaired = _repair_quantity_line(text, amount)
            if repaired is not None and not repaired[2]:  # the quantity itself must be printed
                fits.setdefault((repaired[0], repaired[1]), (start, end))
    if len(fits) != 1:
        return None
    [((quantity, unit_price), (start, end))] = fits.items()
    return quantity, unit_price, start, end


def _columns_item(line: Line, columns: dict[str, tuple[float, float]]) -> LineItem | None:
    """The description is the run of closely spaced words that starts the line, however far
    it reaches ("pack of 12" stays in the description, not the Qty column). Tokens after it
    go to the nearest column."""
    tokens = list(line.tokens)
    run = 1
    while run < len(tokens) and _gap(tokens[run - 1], tokens[run]) <= WORD_GAP * _height(tokens):
        run += 1
    first = min(columns, key=lambda c: _distance(tokens[0].box.center[0], columns[c]))
    cells: dict[str, list[Token]] = {"description": tokens[:run]} if first == "description" else {}
    for token in tokens[run:] if cells else tokens:
        cx = token.box.center[0]
        name = min(columns, key=lambda c: _distance(cx, columns[c]))
        cells.setdefault(name, []).append(token)
    description = cells.get("description", [])
    if not any(_is_word(t) for t in description):
        return None
    amount, _, notes = _read_amount(cells.get("amount", []))
    quantity, _, _ = _read_amount(cells.get("quantity", []))
    unit, _, _ = _read_amount(cells.get("unit_price", []))
    evidence = tuple(
        e for name, cell in cells.items() for e in _evidence(cell, ROLES.get(name, "other"))
    )
    return LineItem(
        line.index,
        _text(description),
        amount,
        quantity,
        unit,
        tuple(sorted(evidence, key=lambda e: e.box.x0)),
        notes=notes if amount is not None else (UNREADABLE,),
    )


def _read_amount(tokens: Sequence[Token]) -> tuple[Decimal | None, int, tuple[str, ...]]:
    """One amount from one token, or from two tokens split where the decimal point should be
    ("592" "96", at most a character height apart). Returns (value, tokens used, notes)."""
    if len(tokens) == 1:
        parsed = parse_amount(tokens[0].text)
        if parsed is None:
            return None, 0, ()
        notes = ("unexpected_currency_symbol",) if _has_currency(tokens[0]) else ()
        if "no_decimal_separator" in parsed.notes:
            notes += (NO_DECIMAL,)
        notes += SOURCE_NOTES.get(tokens[0].method, ())
        return parsed.value, 1, notes
    if len(tokens) == 2:
        whole, cents = tokens
        gap = cents.box.x0 - whole.box.x1
        if (
            AMOUNT_LOCALE.get() == WHOLE
            and re.fullmatch(r"\d{1,3}", whole.text)
            and re.fullmatch(r"\d{3}", cents.text)
            and 0 <= gap <= 1.5 * max(whole.box.height, cents.box.height)
        ):
            # No cents in this currency: "20" "000" is 20.000 split by OCR at its separator.
            return Decimal(whole.text + cents.text), 2, ("thousands_joined",)
        if (
            INTEGER_PART.fullmatch(whole.text)
            and CENTS.fullmatch(cents.text)
            and 0 <= gap <= max(whole.box.height, cents.box.height)
        ):
            value = Decimal(whole.text.replace(",", "") + "." + cents.text)
            return value, 2, ("decimal_point_from_gap",)
    return None, 0, ()


def _check_rows(items: list[LineItem]) -> list[LineItem]:
    """Row-level notes: implied quantity, and a currency sign only one row has. The quantity x
    unit price = amount check for read quantities is rule R-ARITH-003."""
    signed = sum("unexpected_currency_symbol" in i.notes for i in items)
    with_cents = sum(i.amount is not None and NO_DECIMAL not in i.notes for i in items)
    checked = []
    for item in items:
        notes = list(item.notes)
        if "unexpected_currency_symbol" in notes and signed > 1:
            notes.remove("unexpected_currency_symbol")  # several rows have a sign: a currency
        if NO_DECIMAL in notes and with_cents < 2:
            notes.remove(NO_DECIMAL)  # whole amounts may be how this receipt prints them
        quantity, inferred = item.quantity, item.quantity_inferred
        if quantity is None and item.amount is not None and item.unit_price:
            implied = item.amount / item.unit_price
            if implied == implied.to_integral_value() and 1 <= implied <= MAX_IMPLIED_QUANTITY:
                quantity, inferred = implied.to_integral_value(), True
                notes.append("quantity_inferred")
            else:
                notes.append("amount_not_multiple_of_unit_price")
        checked.append(
            replace(item, quantity=quantity, quantity_inferred=inferred, notes=tuple(notes))
        )
    return checked


def _header_columns(line: Line) -> dict[str, tuple[float, float]] | None:
    columns: dict[str, tuple[float, float]] = {}
    for token in line.tokens:
        name = header_word(token)
        if name and name not in columns:
            columns[name] = (token.box.x0, token.box.x1)
    if len(columns) >= 2 and "amount" in columns and "description" in columns:
        return columns
    return None


def _row(item: LineItem, lines: dict[int, Line]) -> tuple[Token, ...]:
    return lines[item.line_index].tokens


def _gap(left: Token, right: Token) -> float:
    return right.box.x0 - left.box.x1


def _height(tokens: Sequence[Token]) -> float:
    return sorted(t.box.height for t in tokens)[len(tokens) // 2]


def _distance(x: float, span: tuple[float, float]) -> float:
    return 0.0 if span[0] <= x <= span[1] else min(abs(x - span[0]), abs(x - span[1]))


def _has_currency(token: Token) -> bool:
    return any(ch in CURRENCY_SIGNS for ch in token.text)


def _is_word(token: Token) -> bool:
    return sum(ch.isalpha() for ch in token.text) >= 2


def _text(tokens: Sequence[Token]) -> str:
    return " ".join(t.text for t in tokens)


def _evidence(tokens: Sequence[Token], role: str) -> tuple[Evidence, ...]:
    """Each word of a row, with what it is in the row (shown separately on the review page)."""
    return tuple(Evidence.of(role, t) for t in tokens)
