"""Re-read the amount column of a photo whose line items did not verify, and let the confirmed
subtotal choose between readings. Design: docs/ITEM_REREAD_DESIGN.md.

    primary     = the original amount if well-formed (it has a decimal point), else the vote
    alternative = the vote, when it differs from the primary
    1. the primaries add up to the subtotal               -> use them      (primaries_sum)
    2. the subtotal is confirmed by another rule, and exactly one choice of at most
       MAX_SWITCHES alternatives adds up                  -> use it        (chosen_by_sum)
    3. anything else                                      -> no change

It also runs on a photo told to retake *only* because numbers were unreadable. If the re-read
then verifies the items and the money fields are confirmed, the verdict becomes human_review
(reason NUMBERS_CONFIRMED), never accept: the photo was readable, the first reading was not.

Changed rows get one new token in the amount cell (method `reread` or `reread_by_sum`), and
extraction runs again, so every rule and status is recomputed as for any document. If the
items still do not verify, the original extraction is kept.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from itertools import combinations

import numpy as np

from documind.domain.geometry import BBox
from documind.extraction.extract import Extraction, ExtractionSettings, extract_fields
from documind.extraction.model import ItemReread, RereadRow
from documind.extraction.tokens import Token, group_lines
from documind.ocr.amount_reread import READS, as_amount, read_cells
from documind.ocr.base import OcrEngine
from documind.ocr.readability import Action, ReadabilityReport
from documind.validation.rules import items_target

MAX_SWITCHES = 2
NUMBERS_CONFIRMED = "numbers_unreadable_but_confirmed_by_reread"
CELL_MARGIN_X = 0.6  # text heights added left and right of the amount column
CELL_MARGIN_Y = 0.3  # text heights added above and below a row
CONFIRMING = frozenset({"R-ARITH-002", "R-TAX-001", "R-PAY-001"})


def reread_items(
    gray: np.ndarray,
    tokens: Sequence[Token],
    x: Extraction,
    engine: OcrEngine,
    dpi: int,
    settings: ExtractionSettings | None = None,
    readability: ReadabilityReport | None = None,
) -> Extraction:
    # A retake only because numbers were unreadable is worth a re-read: the photo may be fine and
    # the page-level OCR wrong (photo rcp-photo-1100: sharp, faint amounts read as letters).
    numbers_only = (
        readability is not None
        and readability.action == Action.RETAKE_PHOTO
        and set(readability.reasons) == {"numbers_unreadable"}
    )
    if x.line_items_status != "unverified" or (
        x.decision.action == "retake_photo" and not numbers_only
    ):
        return x
    lines = {line.index: line for line in group_lines(tokens)}
    items = x.line_items
    rights = [lines[i.line_index].tokens[-1].box for i in items if i.amount is not None]
    if not rights:
        return x
    height = float(np.median([b.height for b in rights]))
    x0 = min(b.x0 for b in rights) - CELL_MARGIN_X * height
    x1 = max(b.x1 for b in rights) + CELL_MARGIN_X * height
    cells, in_cell = [], []
    for item in items:
        band = lines[item.line_index].box
        cells.append(
            BBox(x0, band.y0 - CELL_MARGIN_Y * height, x1, band.y1 + CELL_MARGIN_Y * height)
        )
        in_cell.append([t for t in lines[item.line_index].tokens if x0 <= t.box.center[0] <= x1])
    originals = ["".join(t.text for t in cell) or None for cell in in_cell]
    readings = read_cells(gray, cells, height, engine, dpi, originals)

    primary, alternative = [], []
    for item, original, reading in zip(items, originals, readings, strict=True):
        well_formed = item.amount is not None and (
            (original is not None and as_amount(original) is not None)
            or "decimal_point_from_gap" in item.notes
        )
        p = item.amount if well_formed else reading.value
        primary.append(p)
        alternative.append(reading.value if reading.value not in (None, p) else None)

    target, name = items_target(x.fields)
    choice, outcome = _choose(primary, alternative, target, x, name)
    rows = []
    changed: dict[int, tuple[Decimal, str]] = {}
    for k, (item, original, reading) in enumerate(zip(items, originals, readings, strict=True)):
        value = choice[k] if choice is not None else None
        used = None
        if value is not None and (value != item.amount or not _same_text(original, value)):
            method = "reread" if value == primary[k] else "reread_by_sum"
            changed[k] = (value, method)
            used = value
        rows.append(RereadRow(item.line_index, original, reading.texts, reading.value, used))
    report = ItemReread(outcome, tuple(rows), target)
    if choice is None:
        return replace(x, item_reread=report)

    remove = {t.id for k in changed for t in in_cell[k]}
    new_tokens = [t for t in tokens if t.id not in remove]
    for k, (value, method) in changed.items():
        agreement = readings[k].votes / len(READS)
        new_tokens.append(
            Token(f"reread{items[k].line_index}", f"{value:.2f}", cells[k], agreement, method)
        )
    w, h = x.page_size
    y = extract_fields(new_tokens, w, h, settings or x.settings, readability)
    if y.line_items_status != "verified":
        return replace(x, item_reread=replace(report, outcome="rejected_by_checks"))
    if numbers_only and _money_confirmed(y):
        # The numbers were readable after all: every item re-read and confirmed by the sum, and
        # the money fields confirmed by their rules. Not "accept": a person still looks.
        softened = replace(readability, action=Action.HUMAN_REVIEW, reasons=(NUMBERS_CONFIRMED,))
        y = extract_fields(new_tokens, w, h, settings or x.settings, softened)
    return replace(y, item_reread=report)


def _money_confirmed(x: Extraction) -> bool:
    money = [x.fields[name] for name in ("subtotal", "total") if x.fields[name].value is not None]
    return bool(money) and all(f.confirmed_by for f in money)


def _choose(
    primary: list[Decimal | None],
    alternative: list[Decimal | None],
    target: Decimal | None,
    x: Extraction,
    name: str,
) -> tuple[list[Decimal | None] | None, str]:
    tolerance = x.settings.tolerance
    if target is None:
        return None, "subtotal_unconfirmed"
    if all(p is not None for p in primary) and abs(sum(primary) - target) <= tolerance:
        return primary, "primaries_sum"
    if not CONFIRMING & set(x.fields[name].confirmed_by):
        return None, "subtotal_unconfirmed"
    forced = [k for k, p in enumerate(primary) if p is None]
    if any(alternative[k] is None for k in forced) or len(forced) > MAX_SWITCHES:
        return None, "no_fit"
    optional = [k for k, a in enumerate(alternative) if a is not None and k not in forced]
    hits = []
    for extra in range(MAX_SWITCHES - len(forced) + 1):
        for switch in combinations(optional, extra):
            switched = set(forced) | set(switch)
            values = [alternative[k] if k in switched else primary[k] for k in range(len(primary))]
            if abs(sum(values) - target) <= tolerance:
                hits.append(values)
    if len(hits) == 1:
        return hits[0], "chosen_by_sum"
    return None, "ambiguous" if hits else "no_fit"


def _same_text(original: str | None, value: Decimal) -> bool:
    return original is not None and as_amount(original) == value
