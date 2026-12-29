"""What a reviewer may change on line items, as pure functions (ADR-0072, E3). The API
(`api/app.py`) locks the row, calls these, stores the new `reviewed_items` and appends the
events they return.

- The machine's rows are never changed. A person's value is stored beside it, per attribute,
  with the same record as a reviewed field: value, state, by, at, note.
- **Removing** a row only marks it, and needs a reason. **Adding** a row stores it under a new
  id `a<n>`.
- **Recalculation:** when quantity and unit price are both set and the amount is empty, the
  amount becomes quantity x unit price, rounded half up to cents. It is marked in `computed`,
  and it is recomputed when the quantity or unit price changes later. If a person types the
  amount, it is no longer computed.
- **Disagreeing numbers are not refused.** The rules run again on the effective rows, so
  R-ARITH-003 shows the problem and blocks approval. A reviewer can type what is printed.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from documind.review import ReviewError, same_number
from documind.verification.items import ATTRIBUTES, effective_items

CENT = Decimal("0.01")
NUMERIC = frozenset({"amount", "quantity", "unit_price"})
MONEY = re.compile(r"(-?)(\d{1,9})(?:\.(\d{1,2}))?")
NUMBER = re.compile(r"(\d{1,6})(?:\.(\d{1,3}))?")
# Rows whose description says so may carry a negative amount (a discount, a return).
DISCOUNT = re.compile(
    r"discount|rabatt|remise|descuento|sconto|coupon|voucher|promo|saving|refund|return|"
    r"deposit|pfand|korting|\boff\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ItemEvent:
    """One audit event to append: what changed, from what, to what, and the machine's value."""

    action: str  # correct_item | confirm_item | add_item | remove_item | restore_item
    field: str  # line_items[m4].amount, or line_items[a1] for a whole row
    old_value: str | None
    new_value: str | None
    machine_value: str | None
    note: str | None


def parse_item_value(attribute: str, raw: object) -> str | None:
    """The reviewer's text as the canonical stored string; None clears the value."""
    if attribute not in ATTRIBUTES:
        raise ReviewError("unknown_attribute", f"no item attribute {attribute!r}")
    text = "" if raw is None else str(raw).strip()
    if attribute == "description":
        if not text:
            raise ReviewError("description_required", "a row needs a description")
        if len(text) > 200:
            raise ReviewError("too_long", "at most 200 characters")
        return text
    if not text:
        return None
    if attribute in ("amount", "unit_price"):
        m = MONEY.fullmatch(text)
        if m is None or (m[1] and attribute == "unit_price"):
            raise ReviewError("invalid_amount", f"{text!r} is not an amount (e.g. 5.70)")
        return f"{Decimal(f'{m[1]}{m[2]}.{m[3] or 0}'):.2f}"
    m = NUMBER.fullmatch(text)
    if m is None:
        kind = "a quantity (e.g. 2 or 0.745)" if attribute == "quantity" else "a rate (e.g. 7.5)"
        code = "invalid_quantity" if attribute == "quantity" else "invalid_tax_rate"
        raise ReviewError(code, f"{text!r} is not {kind}")
    value = Decimal(f"{m[1]}.{m[2] or 0}")
    if attribute == "quantity" and value <= 0:
        raise ReviewError("invalid_quantity", "a quantity is more than 0")
    if attribute == "tax_rate" and value > 100:
        raise ReviewError("invalid_tax_rate", "a tax rate is a percentage, 0 to 100")
    return _plain(value)


def edit_row(
    result: dict,
    reviewed_items: dict,
    row_id: str,
    changes: dict[str, object],
    confirm: list[str],
    removed: bool | None,
    by: str,
    at: str,
    note: str | None,
) -> tuple[dict, list[ItemEvent]]:
    """Apply one reviewer's edit of one row. Returns the new `reviewed_items` and the events."""
    state = copy.deepcopy(reviewed_items or {})
    rows = {r["row"]: r for r in effective_items(result, state)}
    if row_id not in rows:
        raise ReviewError("unknown_row", f"no line-item row {row_id!r} here")
    row = rows[row_id]
    record = state.setdefault("rows", {}).setdefault(row_id, {})
    events: list[ItemEvent] = []
    if removed is not None:
        if changes or confirm:
            raise ReviewError("one_change", "remove or restore a row on its own")
        if removed == row["removed"]:
            raise ReviewError(
                "no_change", f"row {row_id} is already {'removed' if removed else 'kept'}"
            )
        if removed and not (note or "").strip():
            raise ReviewError("note_required", "Removing a row needs a note (why)")
        record["removed"] = removed
        record["removal"] = {"by": by, "at": at, "note": note} if removed else None
        events.append(
            ItemEvent(
                "remove_item" if removed else "restore_item",
                f"line_items[{row_id}]",
                "removed" if not removed else _summary(row),
                "removed" if removed else _summary(row),
                _summary(row, machine=True) if row["origin"] == "machine" else None,
                note,
            )
        )
        return state, events
    if row["removed"]:
        raise ReviewError("row_removed", f"row {row_id} is removed; restore it first")
    if not changes and not confirm:
        raise ReviewError("no_change", "nothing to change")
    reviewed = record.setdefault("reviewed", {})
    computed = set(record.get("computed", []))
    for attribute in confirm:
        if attribute not in ATTRIBUTES:
            raise ReviewError("unknown_attribute", f"no item attribute {attribute!r}")
        if row["origin"] != "machine" or row["machine"][attribute] is None:
            raise ReviewError("nothing_to_confirm", f"row {row_id} has no machine {attribute}")
        if attribute in changes:
            raise ReviewError("one_change", f"confirm or change {attribute}, not both")
    for attribute, raw in changes.items():
        value = parse_item_value(attribute, raw)
        machine = row["machine"][attribute] if row["origin"] == "machine" else None
        old = row[attribute]
        if attribute == "amount":
            computed.discard("amount")
            if value is not None and value.startswith("-") and not _may_be_negative(row):
                raise ReviewError(
                    "negative_amount", "only a discount or return row may have a negative amount"
                )
        if attribute in NUMERIC and value != machine and same_number(value, machine):
            # The machine's own number retyped ("370" -> "370.00") is a confirmation, so a
            # critical doubt about it needs its reason (audit F-07).
            value = machine
        same = row["origin"] == "machine" and value == machine
        reviewed[attribute] = _record(value, "confirmed" if same else "corrected", by, at, note)
        events.append(
            ItemEvent(
                "confirm_item" if same else "correct_item",
                f"line_items[{row_id}].{attribute}",
                old,
                value,
                machine,
                note,
            )
        )
    for attribute in confirm:
        value = row["machine"][attribute]
        reviewed[attribute] = _record(value, "confirmed", by, at, note)
        events.append(
            ItemEvent(
                "confirm_item",
                f"line_items[{row_id}].{attribute}",
                row[attribute],
                value,
                value,
                note,
            )
        )
    events += _recalculate(result, state, row_id, reviewed, computed, changes, by, at)
    record["computed"] = sorted(computed)
    return state, events


def add_row(
    result: dict,
    reviewed_items: dict,
    after: str | None,
    values: dict[str, object],
    by: str,
    at: str,
    note: str | None,
) -> tuple[dict, str, list[ItemEvent]]:
    """Add a row after `after` (None: first). Returns the new state, the row id, the events."""
    state = copy.deepcopy(reviewed_items or {})
    rows = {r["row"] for r in effective_items(result, state)}
    if after is not None and after not in rows:
        raise ReviewError("unknown_row", f"no line-item row {after!r} to add after")
    n = int(state.get("next_added", 1))
    row_id = f"a{n}"
    state["next_added"] = n + 1
    parsed = {a: parse_item_value(a, values.get(a)) for a in ATTRIBUTES if a in values}
    if "description" not in parsed:
        raise ReviewError("description_required", "a row needs a description")
    parsed = {a: v for a, v in parsed.items() if v is not None}
    stub = {"description": parsed["description"], "machine": {"amount": None}}
    if parsed.get("amount", "").startswith("-") and not _may_be_negative(stub):
        raise ReviewError(
            "negative_amount", "only a discount or return row may have a negative amount"
        )
    reviewed = {a: _record(v, "corrected", by, at, note) for a, v in parsed.items()}
    state.setdefault("rows", {})[row_id] = {"added": True, "after": after, "reviewed": reviewed}
    computed: set[str] = set()
    events = [
        ItemEvent(
            "add_item",
            f"line_items[{row_id}]",
            None,
            json.dumps(parsed, sort_keys=True),
            None,
            note,
        )
    ]
    events += _recalculate(result, state, row_id, reviewed, computed, parsed, by, at)
    state["rows"][row_id]["computed"] = sorted(computed)
    return state, row_id, events


def _recalculate(result, state, row_id, reviewed, computed, changes, by, at) -> list[ItemEvent]:
    """Amount = quantity x unit price when the amount is empty or was computed before."""
    row = next(r for r in effective_items(result, state) if r["row"] == row_id)
    quantity, price = row["quantity"], row["unit_price"]
    touched = bool({"quantity", "unit_price"} & set(changes))
    if quantity is None or price is None or "amount" in changes:
        return []
    if not (row["amount"] is None or ("amount" in computed and touched)):
        return []
    value = f"{(Decimal(quantity) * Decimal(price)).quantize(CENT, rounding=ROUND_HALF_UP):.2f}"
    if value == row["amount"]:
        return []
    note = f"computed: {quantity} x {price}"
    reviewed["amount"] = _record(value, "corrected", by, at, note)
    computed.add("amount")
    machine = row["machine"]["amount"] if row["origin"] == "machine" else None
    return [
        ItemEvent(
            "correct_item", f"line_items[{row_id}].amount", row["amount"], value, machine, note
        )
    ]


def _record(value: str | None, state: str, by: str, at: str, note: str | None) -> dict:
    return {"value": value, "state": state, "by": by, "at": at, "note": note}


def _may_be_negative(row: dict) -> bool:
    machine = row["machine"].get("amount")
    return bool(DISCOUNT.search(row.get("description") or "")) or str(machine or "").startswith("-")


def _summary(row: dict, machine: bool = False) -> str:
    values = row["machine"] if machine else row
    return json.dumps(
        {a: values.get(a) for a in ATTRIBUTES if values.get(a) is not None}, sort_keys=True
    )


def _plain(value: Decimal) -> str:
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text
