"""The discrepancy engine (E1, ADR-0072, docs/VERIFICATION_DESIGN.md section 3).

It reads a stored result together with the reviewer's values, and reports every value that the
evidence says is probably wrong. It is a pure function of what is stored and changes nothing.

- **Severity comes from fixed rules.** The table in the design document says which condition
  gives which severity and why. Nothing is learned and no probability is computed.
- **The signals stay separate.** OCR agreement, calibrated confidence, re-read support and rule
  outcomes are each reported in their own units. Nothing blends them into one score.
- **Candidates are not corrections.** Each alternative lists its supports, for example
  "4 of 6 reads" or "2 x 14.86 = 29.72". A vote is one kind of support, never proof, and no
  candidate is marked verified.
- **The checks run on effective values**, the reviewer's where there is one. Discrepancies
  about a reading (lost decimal, re-read disagrees, amount missing) apply only while the value
  is still the machine's. Arithmetic discrepancies always apply. A person keeps a flagged value
  with `resolved` (value, reason). The record holds the value it was kept for, so it no longer
  applies once that value changes.

This stage implements the critical kinds. Warnings and informational kinds come in stage S4.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import product

from documind import review as rv
from documind.normalize.amounts import as_amount
from documind.schemas import MONEY_FIELDS
from documind.verification.items import effective_items, is_machine_value, rule_line, rule_rows

CRITICAL, WARNING, INFO = "critical", "warning", "info"
# Bumped when the set of rules changes, so a page can say which checks a list comes from.
# 2: a delivery note's rows need no amount (ADR-0075).
VERSION = 2
KINDS = (
    "item_amount_missing", "lost_decimal", "reread_disagrees", "qty_price_mismatch",
    "items_unbalanced", "total_mismatch", "date_out_of_range", "field_conflict",
)  # fmt: skip
SEVERITY_ORDER = {CRITICAL: 0, WARNING: 1, INFO: 2}
CENT = Decimal("0.01")
# Rules whose pass confirms a subtotal or total without the items (as in reread_items).
CONFIRMING = ("R-ARITH-002", "R-TAX-001", "R-PAY-001")
MAX_COMBINATIONS = 4096
MIN_DIGIT_READS = 2  # a decimal-less reading must repeat to become a candidate
CROP_MARGIN = 0.01  # of the page, around the evidence boxes
DATE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})")

WHY = {
    "item_amount_missing": "A row without an amount means the item sum cannot be checked",
    "lost_decimal": "A money value that feeds the item sum is probably misread",
    "reread_disagrees": "Reading the amount cell again gave a different value",
    "qty_price_mismatch": "The row's own arithmetic does not hold",
    "items_unbalanced": "The line items do not add up to a confirmed subtotal or total",
    "total_mismatch": "The total does not follow from the subtotal and tax",
    "date_out_of_range": "The date is impossible for a document received now",
    "field_conflict": "Different readings of a money or required value, and no rule chose",
}


@dataclass(frozen=True)
class Verification:
    """Everything the review envelope and the approval need, computed once."""

    values: dict[str, str | None]  # effective field values
    items: list[dict]  # effective rows (removed ones marked)
    checks: list[dict]  # the rules on effective values and rows
    discrepancies: list[dict]

    @property
    def counts(self) -> dict[str, dict[str, int]]:
        """Open and total per severity ("2 of 5 resolved")."""
        return {
            severity: {
                "open": sum(
                    d["severity"] == severity and d["status"] == "open" for d in self.discrepancies
                ),
                "total": sum(d["severity"] == severity for d in self.discrepancies),
            }
            for severity in (CRITICAL, WARNING, INFO)
        }

    @property
    def open_critical(self) -> list[dict]:
        return [
            d for d in self.discrepancies if d["severity"] == CRITICAL and d["status"] == "open"
        ]


def verify(
    result: dict,
    reviewed: dict | None = None,
    reviewed_items: dict | None = None,
    resolved: dict | None = None,
    today: dt.date | None = None,
) -> Verification:
    reviewed = reviewed or {}
    today = today or dt.date.today()
    values = rv.effective(result, reviewed)
    rows = effective_items(result, reviewed_items)
    checks = rv.recheck(result, values, today, rule_rows(rows))
    ctx = _Context(result, reviewed, values, [r for r in rows if not r["removed"]], checks, today)
    found = [*_item_discrepancies(ctx), *_field_discrepancies(ctx)]
    unbalanced = _items_unbalanced(ctx)
    if unbalanced is not None:
        _sum_search(ctx, unbalanced, found)
        found.append(unbalanced)
    for d in found:
        record = (resolved or {}).get(d["id"])
        if record is not None and record.get("basis") == d["basis"]:
            d["status"] = "resolved"
            d["resolution"] = {k: record.get(k) for k in ("kind", "by", "at", "note")}
    found.sort(key=_order)
    return Verification(values, rows, checks, found)


def discrepancies(result: dict, *args, **kwargs) -> list[dict]:
    return verify(result, *args, **kwargs).discrepancies


@dataclass
class _Context:
    result: dict
    reviewed: dict
    values: dict[str, str | None]
    live: list[dict]
    checks: list[dict]
    today: dt.date

    def __post_init__(self) -> None:
        self.tolerance = _dec(self.result.get("settings", {}).get("tolerance")) or Decimal("0")
        reread = self.result.get("item_reread") or {}
        self.reread = {r["line"]: r for r in reread.get("rows", [])}
        self.machine_items = {i["line"]: i for i in self.result.get("line_items", [])}

    def corrected(self, name: str) -> bool:
        """A person typed another value; a confirmation keeps the machine's reading."""
        return self.reviewed.get(name, {}).get("state") == "corrected"

    def check(self, rule: str, field: str | None = None) -> dict | None:
        return next(
            (
                c
                for c in self.checks
                if c["rule"] == rule and (field is None or field in c["fields"])
            ),
            None,
        )

    def rules_on(self, field: str) -> list[dict]:
        return [
            {"rule": c["rule"], "outcome": c["outcome"]}
            for c in self.checks
            if field in c["fields"] and c["outcome"] != "not_applicable"
        ]


# ---------------------------------------------------------------- line items


def _item_discrepancies(ctx: _Context) -> list[dict]:
    with_cents = [r for r in ctx.live if r["amount"] is not None and "." in str(r["amount"])]
    quantities_only = rv.kind_of(ctx.result) == "delivery_note"  # it prints no prices
    out = []
    for row in ctx.live:
        amount = _dec(row["amount"])
        machine = is_machine_value(row, "amount")
        reread = ctx.reread.get(row["line"]) if row["origin"] == "machine" else None
        item = ctx.machine_items.get(row["line"], {})
        rule_field = f"line_items[{rule_line(row)}]"
        arith = ctx.check("R-ARITH-003", rule_field)
        fired: list[tuple[str, str]] = []
        if amount is None and not (quantities_only and row["unit_price"] is None):
            fired.append(("item_amount_missing", f"No readable amount for '{_desc(row)}'"))
        elif machine and "." not in str(row["amount"]) and len(with_cents) >= 2:
            fired.append(
                (
                    "lost_decimal",
                    f"Amount {row['amount']} has no decimal point while the other rows print cents",
                )
            )
        vote = _dec(reread.get("vote")) if reread else None
        if (
            machine
            and amount is not None
            and vote is not None
            and reread.get("used") is None
            and vote != amount
        ):
            k = sum(as_amount(t) == vote for t in reread["readings"])
            fired.append(
                (
                    "reread_disagrees",
                    f"Read as {row['amount']} on the page; the amount cell read again gives "
                    f"{vote:.2f} in {k} of {len(reread['readings'])} reads",
                )
            )
        if arith is not None and arith["outcome"] == "fail":
            fired.append(
                (
                    "qty_price_mismatch",
                    f"{row['quantity']} x {row['unit_price']} = {arith['expected']}, but the "
                    f"amount is {row['amount']}",
                )
            )
        if not fired:
            continue
        code, message = fired[0]
        evidence = [e for e in item.get("evidence", []) if e["role"] == "amount"] if machine else []
        boxes = evidence or item.get("evidence", [])
        out.append(
            {
                "id": f"item:{row['row']}:amount:{code}",
                "code": code,
                "also": [c for c, _ in fired[1:]],
                "severity": CRITICAL,
                "target": {
                    "kind": "item",
                    "row": row["row"],
                    "line": row["line"],
                    "attribute": "amount",
                },
                "message": message,
                "why_severity": WHY[code],
                "value": row["amount"],
                "machine_value": row["machine"]["amount"],
                "basis": f"amount={row['amount']}",
                "candidates": _amount_candidates(row, reread, amount),
                "signals": {
                    "ocr_agreement": _min_agreement(evidence),
                    "read_by": _read_by(evidence),
                    "confidence": None,  # line items have no calibrated confidence
                    "rules": [
                        {"rule": c["rule"], "outcome": c["outcome"]}
                        for c in ctx.checks
                        if c["rule"] == "R-ARITH-001"
                        or (c["rule"] == "R-ARITH-003" and rule_field in c["fields"])
                    ],
                    "row_notes": list(item.get("notes", [])),
                },
                "evidence": [_ev(e) for e in boxes],
                "crop": _crop(boxes),
                "status": "open",
                "resolution": None,
            }
        )
    return out


def _amount_candidates(row: dict, reread: dict | None, current: Decimal | None) -> list[dict]:
    """Every alternative amount with its supports; the current value is not a candidate."""
    supports: dict[Decimal, list[dict]] = {}

    def add(value: Decimal, source: str, detail: str, **extra) -> None:
        supports.setdefault(value, []).append({"source": source, "detail": detail, **extra})

    if reread is not None:
        texts = reread["readings"]
        vote = _dec(reread.get("vote"))
        reads = Counter(v for v in (as_amount(t) for t in texts) if v is not None)
        for value, k in reads.items():
            source = "reread_vote" if value == vote else "reread_reading"
            add(value, source, f"{k} of {len(texts)} reads", reads=k)
        # A reading without a decimal point ("579") is the same number with the point lost only
        # if it has as many digits as the readings that kept one ("5.70"); "99309" beside
        # "55.59" is a different misreading, not a candidate.
        lengths = {len(str(v).replace(".", "").lstrip("-")) for v in reads}
        plain = Counter(t.strip() for t in texts if t.strip().isdigit() and len(t.strip()) >= 3)
        for text, k in plain.items():
            if k >= MIN_DIGIT_READS and (not lengths or len(text) in lengths):
                value = Decimal(f"{text[:-2]}.{text[-2:]}")
                detail = f"{k} of {len(texts)} reads as {text} (no decimal point)"
                add(value, "reread_digits", detail, reads=k)
    quantity, price = _dec(row["quantity"]), _dec(row["unit_price"])
    if quantity is not None and price is not None:
        value = (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
        add(value, "qty_x_unit_price", f"{row['quantity']} x {row['unit_price']} = {value:.2f}")
    supports.pop(current, None)
    return _ranked([{"value": f"{v:.2f}", "supports": s} for v, s in supports.items()])


def _ranked(candidates: list[dict]) -> list[dict]:
    """Most independent kinds of support first (the re-read, the row's arithmetic, the item
    sum), then most reads, then the value. The order is a display order: it does not say which
    candidate is right, and the UI must not pre-fill the first."""

    def key(c: dict) -> tuple:
        kinds = {s["source"].split("_")[0] for s in c["supports"]}
        reads = max((s.get("reads", 0) for s in c["supports"]), default=0)
        return (-len(kinds), -reads, Decimal(c["value"]))

    return sorted(candidates, key=key)


def _items_unbalanced(ctx: _Context) -> dict | None:
    check = ctx.check("R-ARITH-001")
    if check is None or not ctx.live:
        return None
    name = "subtotal" if _dec(ctx.values.get("subtotal")) is not None else "total"
    confirmed = any(
        c["rule"] in CONFIRMING and c["outcome"] == "pass" and name in c["fields"]
        for c in ctx.checks
    )
    missing = [r for r in ctx.live if r["amount"] is None]
    target = _items_target(ctx)
    if check["outcome"] == "fail":
        message = check["message"]
    elif check["outcome"] == "unable_to_evaluate" and missing and confirmed and target is not None:
        message = (
            f"{len(missing)} of {len(ctx.live)} rows have no amount, so the items cannot be "
            f"checked against the {name} {target:.2f}"
        )
    else:
        return None
    evidence = [e for e in ctx.result["fields"][name]["evidence"] if e["role"] == "value"]
    amounts = ";".join(f"{r['row']}={r['amount']}" for r in ctx.live)
    return {
        "id": "document:line_items:sum:items_unbalanced",
        "code": "items_unbalanced",
        "also": [],
        "severity": CRITICAL,
        "target": {"kind": "document", "attribute": "line_items", "field": name},
        "message": message,
        "why_severity": WHY["items_unbalanced"],
        "value": check.get("observed"),
        "machine_value": None,
        "basis": amounts,
        "candidates": [],
        "signals": {
            "ocr_agreement": None,
            "read_by": None,
            "confidence": None,
            "rules": [
                {"rule": c["rule"], "outcome": c["outcome"]}
                for c in ctx.checks
                if c["rule"] == "R-ARITH-001" or (c["rule"] in CONFIRMING and name in c["fields"])
            ],
            "row_notes": [],
            "target_confirmed": confirmed,
        },
        "evidence": [_ev(e) for e in evidence],
        "crop": _crop(evidence),
        "sum_search": {"outcome": "not_run", "target": f"{target:.2f}" if target else None},
        "status": "open",
        "resolution": None,
    }


def _sum_search(ctx: _Context, unbalanced: dict, found: list[dict]) -> None:
    """Is there exactly one choice among the flagged rows' candidates that makes the rows add up
    to a confirmed target? Reported as found; a unique fit adds a `sum` support, never a value."""
    search = unbalanced["sum_search"]
    target = _items_target(ctx)
    if not unbalanced["signals"]["target_confirmed"] or target is None:
        search["outcome"] = "target_unconfirmed"
        return
    flagged = {d["target"]["row"]: d for d in found if d["target"]["kind"] == "item"}
    fixed = Decimal("0")
    options: list[list[Decimal]] = []
    varied = []
    for row in ctx.live:
        amount = _dec(row["amount"])
        if row["row"] in flagged:
            choices = [Decimal(c["value"]) for c in flagged[row["row"]]["candidates"]]
            choices += [amount] if amount is not None else []
            options.append(choices)
            varied.append(row)
        elif amount is not None:
            fixed += amount
    size = 1
    for choices in options:
        size *= len(choices)
    if size == 0:
        search["outcome"] = "none"
        return
    if size > MAX_COMBINATIONS:
        search["outcome"] = "too_many"
        return
    fits = [
        c for c in product(*options) if abs(fixed + sum(c, Decimal("0")) - target) <= ctx.tolerance
    ]
    if not fits:
        search["outcome"] = "none"
        return
    if len(fits) > 1:
        search["outcome"] = "ambiguous"
        search["fits"] = len(fits)
        return
    search["outcome"] = "unique"
    name = unbalanced["target"]["field"]
    search["assignment"] = [
        {"row": row["row"], "value": f"{value:.2f}"}
        for row, value in zip(varied, fits[0], strict=True)
    ]
    detail = (
        f"with this value and the others in the item-sum discrepancy, the {len(ctx.live)} rows "
        f"add up to the {name} {target:.2f}"
    )
    for row, value in zip(varied, fits[0], strict=True):
        d = flagged[row["row"]]
        for candidate in d["candidates"]:
            if Decimal(candidate["value"]) == value:
                candidate["supports"].append({"source": "sum", "detail": detail})
        d["candidates"] = _ranked(d["candidates"])


def _items_target(ctx: _Context) -> Decimal | None:
    """What the rows must add up to (as `validation.rules.items_target`, on effective values)."""
    sub, total, tax = (_dec(ctx.values.get(k)) for k in ("subtotal", "total", "tax"))
    if sub is not None:
        return sub
    if total is None:
        return None
    return total - tax if tax is not None and not ctx.result.get("tax_included") else total


# ---------------------------------------------------------------- fields


def _field_discrepancies(ctx: _Context) -> list[dict]:
    out = []
    fields = ctx.result["fields"]
    total = ctx.check("R-ARITH-002")
    if total is not None and total["outcome"] == "fail":
        candidates = []
        if total.get("expected") is not None:
            candidates = [
                {
                    "value": total["expected"],
                    "supports": [{"source": "arithmetic", "detail": total["message"]}],
                }
            ]
        out.append(
            _field(
                ctx,
                "total",
                "total_mismatch",
                f"The total {total['observed']} does not equal {total['expected']} "
                f"({total['message']})",
                candidates,
            )
        )
    date = ctx.check("R-DATE-001")
    if date is not None and date["outcome"] == "fail":
        out.append(
            _field(
                ctx,
                "date",
                "date_out_of_range",
                f"The date {ctx.values['date']} is before 2000 or after tomorrow",
                _date_candidates(ctx),
            )
        )
    required = rv.required_for(ctx.result)
    for name, f in fields.items():
        if ctx.corrected(name):
            continue
        if f["status"] == "conflict" and (name in MONEY_FIELDS or name in required):
            candidates = [
                {
                    "value": str(c["value"]),
                    "supports": [{"source": "reading", "detail": f"read as '{c['raw_text']}'"}],
                }
                for c in f.get("candidates", [])
                if c.get("value") is not None
            ]
            out.append(
                _field(ctx, name, "field_conflict", f"Several readings of {name}", candidates)
            )
        elif name in MONEY_FIELDS and _lost_decimal_field(ctx, name, f):
            value = Decimal(f["value"]) / 100
            out.append(
                _field(
                    ctx,
                    name,
                    "lost_decimal",
                    f"{name} {f['value']} has no decimal point while the other amounts print cents",
                    [
                        {
                            "value": f"{value:.2f}",
                            "supports": [
                                {
                                    "source": "decimal_inserted",
                                    "detail": "a decimal point before the last two digits",
                                }
                            ],
                        }
                    ],
                )
            )
    return out


def _lost_decimal_field(ctx: _Context, name: str, f: dict) -> bool:
    raw = f.get("raw_text") or ""
    if f["value"] is None or "." in str(f["value"]) or not any(ch.isdigit() for ch in raw):
        return False
    if re.search(r"\d[.,:;]\d", raw):
        return False
    others = [ctx.values.get(n) for n in MONEY_FIELDS if n != name]
    others += [r["amount"] for r in ctx.live]
    return sum(v is not None and "." in str(v) for v in others) >= 2


def _date_candidates(ctx: _Context) -> list[dict]:
    f = ctx.result["fields"]["date"]
    if ctx.corrected("date") or not f.get("raw_text"):
        return []
    m = DATE.search(f["raw_text"])
    if m is None:
        return []
    a, b, year = int(m[1]), int(m[2]), int(m[3])
    year += 2000 if year < 100 else 0
    out = []
    for day, month, how in ((a, b, "day/month"), (b, a, "month/day")):
        try:
            value = dt.date(year, month, day)
        except ValueError:
            continue
        if value.isoformat() == ctx.values["date"]:
            continue
        if dt.date(2000, 1, 1) <= value <= ctx.today + dt.timedelta(days=1):
            out.append(
                {
                    "value": value.isoformat(),
                    "supports": [
                        {"source": "date_other_order", "detail": f"'{f['raw_text']}' read as {how}"}
                    ],
                }
            )
    return out


def _field(ctx: _Context, name: str, code: str, message: str, candidates: list[dict]) -> dict:
    f = ctx.result["fields"][name]
    machine = not ctx.corrected(name)
    evidence = [e for e in f.get("evidence", []) if e["role"] == "value"]
    return {
        "id": f"field:{name}:value:{code}",
        "code": code,
        "also": [],
        "severity": CRITICAL,
        "target": {"kind": "field", "field": name, "attribute": "value"},
        "message": message,
        "why_severity": WHY[code],
        "value": ctx.values.get(name),
        "machine_value": f.get("value"),
        "basis": f"value={ctx.values.get(name)}",
        "candidates": [c for c in candidates if c["value"] != ctx.values.get(name)],
        "signals": {
            "ocr_agreement": _min_agreement(evidence) if machine else None,
            "read_by": _read_by(evidence) if machine else None,
            "confidence": f.get("confidence") if machine else None,
            "rules": ctx.rules_on(name),
            "row_notes": [],
        },
        "evidence": [_ev(e) for e in f.get("evidence", [])],
        "crop": _crop(evidence or f.get("evidence", [])),
        "status": "open",
        "resolution": None,
    }


# ---------------------------------------------------------------- helpers


def _dec(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _desc(row: dict) -> str:
    return row["description"] or row["row"]


def _ev(e: dict) -> dict:
    # `page`: index into the extraction's page images; one page image today (page.png).
    return {"role": e["role"], "text": e["text"], "bbox": e["bbox"], "page": 0}


def _min_agreement(evidence: list[dict]) -> float | None:
    values = [e["ocr_agreement"] for e in evidence if e.get("ocr_agreement") is not None]
    return min(values) if values else None


def _read_by(evidence: list[dict]) -> str | None:
    methods = sorted({e["read_by"] for e in evidence if e.get("read_by")})
    return ", ".join(methods) or None


def _crop(evidence: list[dict]) -> dict | None:
    boxes = [e["bbox"] for e in evidence if e.get("bbox")]
    if not boxes:
        return None
    return {
        "page": 0,
        "x0": round(max(0.0, min(b["x0"] for b in boxes) - CROP_MARGIN), 4),
        "y0": round(max(0.0, min(b["y0"] for b in boxes) - CROP_MARGIN), 4),
        "x1": round(min(1.0, max(b["x1"] for b in boxes) + CROP_MARGIN), 4),
        "y1": round(min(1.0, max(b["y1"] for b in boxes) + CROP_MARGIN), 4),
    }


def _order(d: dict) -> tuple:
    y = d["crop"]["y0"] if d["crop"] else 2.0
    return (SEVERITY_ORDER[d["severity"]], y, d["id"])
