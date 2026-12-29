"""Effective line items: the machine's rows with the reviewer's rows beside them (ADR-0072,
docs/VERIFICATION_DESIGN.md section 5). Pure functions.

`extractions.reviewed_items` (migration 0008):

    {"rows": {"m4":  {"reviewed": {"amount": {"value": "5.70", "state": "corrected",
                                             "by": ..., "at": ..., "note": ...}},
                      "computed": []},
              "m11": {"removed": true, "removal": {"by": ..., "at": ..., "note": ...}},
              "a1":  {"added": true, "after": "m23", "reviewed": {...}}},
     "next_added": 2}

Each attribute a person set has the same record as a reviewed field (`extractions.reviewed`):
value, state (`corrected` or `confirmed`), by, at, note. The effective row repeats it under
`reviewed`, so the page attributes an item edit as it does a field edit.

A machine row's id is `m<line>` (its line index, unique within an extraction); an added row's
is `a<n>`. The machine's result is never written: a removed machine row is only marked.
"""

from __future__ import annotations

ATTRIBUTES = ("description", "quantity", "unit_price", "tax_rate", "amount")
ADDED_LINE_BASE = 100_000  # rule rows need an int line; added rows get 100000 + n


def machine_row_id(line: int) -> str:
    return f"m{line}"


def effective_items(result: dict, reviewed_items: dict | None) -> list[dict]:
    """Every row (removed ones too, marked), in page order, added rows after their anchor."""
    overlay = (reviewed_items or {}).get("rows", {})
    rows: list[dict] = []
    for item in result.get("line_items", []):
        rid = machine_row_id(item["line"])
        machine = {k: item.get(k) for k in ATTRIBUTES}
        rows.append(_row(rid, item["line"], "machine", machine, overlay.get(rid, {})))
    added = [(rid, r) for rid, r in overlay.items() if r.get("added")]
    added.sort(key=lambda pair: int(pair[0][1:]))
    for rid, record in added:
        row = _row(rid, None, "added", dict.fromkeys(ATTRIBUTES), record)
        anchor = record.get("after")
        if anchor is None:
            at = 0
        else:  # an unknown anchor puts the row last
            at = next((k + 1 for k, r in enumerate(rows) if r["row"] == anchor), len(rows))
        # Rows added earlier after the same anchor stay before this one.
        while at < len(rows) and rows[at]["origin"] == "added":
            at += 1
        rows.insert(at, row)
    return rows


def _row(rid: str, line: int | None, origin: str, machine: dict, record: dict) -> dict:
    reviewed = record.get("reviewed", {})
    effective = {k: reviewed[k]["value"] if k in reviewed else machine[k] for k in ATTRIBUTES}
    return {
        "row": rid,
        "line": line,  # null for an added row: it has no machine reading or evidence
        "origin": origin,
        "removed": bool(record.get("removed")),
        "removal": record.get("removal"),
        **effective,
        "machine": machine,
        "reviewed": {k: dict(v) for k, v in reviewed.items()},
        "computed": list(record.get("computed", [])),
    }


def rule_line(row: dict) -> int:
    """The int line the validation rules report a row by."""
    if row["line"] is not None:
        return row["line"]
    return ADDED_LINE_BASE + int(row["row"][1:])


def rule_rows(rows: list[dict]) -> list[dict]:
    """The rows `review.recheck` checks: not removed, in the machine's item shape."""
    return [
        {
            "line": rule_line(r),
            "description": r["description"] or "",
            "amount": r["amount"],
            "quantity": r["quantity"],
            "unit_price": r["unit_price"],
        }
        for r in rows
        if not r["removed"]
    ]


def is_machine_value(row: dict, attribute: str) -> bool:
    """True while the row's value is the machine's reading: no person typed another value.
    A person *confirming* the reading keeps it the machine's; a doubt about it stays until it
    is resolved with a reason (ADR-0072)."""
    if row["origin"] != "machine":
        return False
    record = row["reviewed"].get(attribute)
    return record is None or record.get("state") != "corrected"
