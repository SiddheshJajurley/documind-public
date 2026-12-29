"""Arithmetic, tax, payment and date rules over extracted fields and line items.

Rules check and report; they never change a value (proposal F). Money is Decimal.

**Printed amounts must agree exactly** (tolerance 0 by default). Adding up printed amounts
involves no rounding, and a 1-cent allowance let a misread digit through: "12.71" read as
"12.72" summed to 322.39 against 322.38 and the items were marked verified (E21, photo
rcp-photo-1107). A deployment whose bills print a round-off line can set a tolerance (FIN-06).
Only R-TAX-001 compares against a value *computed* here (tax from the rate), which needs a
rounding allowance: TAX_ROUNDING.

| Rule | Check |
|---|---|
| R-ARITH-001 | sum of item amounts = subtotal (or total, if none); every row needs an amount |
| R-ARITH-002 | total = subtotal (tax included) or subtotal + tax (tax excluded), plus any printed |
|             | service charge and minus any printed discount (`adjustments`) |
| R-ARITH-003 | quantity x unit price = amount, for every item with a read quantity |
| R-TAX-001   | tax = total x rate / (100 + rate) (included) or subtotal x rate / 100 (excluded) |
| R-TAX-002   | CGST = SGST, when both are printed (split GST) |
| R-PAY-001   | amount paid = total; less (a partial payment) is a warning: review |
| R-DATE-001  | 2000-01-01 <= date <= tomorrow |
| R-DATE-002  | due date >= date |
| R-DATE-003  | due date = date + N days, when the page prints payment terms "Net N" |
| R-REQ-001   | the required fields (total, date, document number by default) are present |
| R-CRN-001   | credit notes: the original invoice number looks like an invoice number, and is not |
|             | the credit note's own number |
| R-QTY-001   | delivery notes: every item's quantity is a positive whole number |
| R-QTY-002   | delivery notes: the quantities add up to the printed total quantity |

Credit notes: amounts printed as negative ("-1,234.56", "(1,234.56)", "1,234.56 CR") are read
as positive credits before these rules run (`extraction.extract`), so the same arithmetic holds.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from documind.extraction.model import Candidate, Field, LineItem, Status, ValidationResult

CENT = Decimal("0.01")
TAX_ROUNDING = CENT  # tax computed from a rate can differ from the printed tax by rounding
# Total and date from the start; document number since ADR-0027 (your decision, 2026-10-22).
REQUIRED = ("total", "date", "document_number")
INVOICE_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{2,}")


def validate(
    fields: dict[str, Field],
    items: Sequence[LineItem],
    today: dt.date,
    tolerance: Decimal = Decimal("0"),
    net_days: int | None = None,
    required: Sequence[str] = REQUIRED,
    kind: str | None = None,
    adjustments: Sequence[tuple[str, Decimal]] = (),
) -> list[ValidationResult]:
    """`net_days`: the N of payment terms "Net N" printed on the page, if any. `required`: the
    fields R-REQ-001 demands (a deployment setting). `kind`: the document type; credit and
    delivery notes have rules of their own."""
    total, sub, tax, paid, date = (
        fields[k].value for k in ("total", "subtotal", "tax", "amount_paid", "date")
    )
    tax_candidates = fields["tax"].candidates
    included = any(c.tax_included for c in tax_candidates)
    results = [
        _items_sum(items, sub, total, included, tax, tolerance),
        _total(total, sub, tax, included, tolerance, adjustments),
        *_items_arithmetic(items, tolerance),
        _tax_rate(tax_candidates, total, sub, tax, included, max(tolerance, TAX_ROUNDING)),
        _split_gst(tax_candidates, tolerance),
        _paid(paid, total, tolerance),
        _date(date, today),
        *_due_date(date, fields["due_date"].value, net_days),
        _required(fields, required),
    ]
    if kind == "credit_note":
        results.append(_original_invoice(fields))
    if kind == "delivery_note":
        results += _quantities(items, fields.get("total_quantity"))
    return [r for r in results if r is not None]


def _original_invoice(fields: dict[str, Field]) -> ValidationResult | None:
    original = fields["original_invoice_number"].value
    if original is None:
        return None  # R-REQ-001 reports it
    own = fields["document_number"].value
    looks = bool(INVOICE_NUMBER.fullmatch(original)) and any(ch.isdigit() for ch in original)
    ok = looks and original != own
    return ValidationResult(
        "R-CRN-001",
        "pass" if ok else "fail",
        "error",
        ("original_invoice_number",),
        "the original invoice number looks like an invoice number, not this credit note's own",
        str(original),
    )


def _quantities(items: Sequence[LineItem], total: Field | None) -> list[ValidationResult]:
    if not items:
        return [
            ValidationResult(
                "R-QTY-001", "unable_to_evaluate", "error", ("line_items",), "no items found"
            )
        ]
    bad = [i for i in items if i.quantity is None or i.quantity <= 0 or i.quantity % 1 != 0]
    results = [
        ValidationResult(
            "R-QTY-001",
            "fail" if bad else "pass",
            "error",
            ("line_items",),
            f"{len(bad)} of {len(items)} rows have no positive whole quantity"
            if bad
            else f"{len(items)} rows, each with a positive whole quantity",
        )
    ]
    printed = total.value if total is not None else None
    if not isinstance(printed, Decimal):
        results.append(
            ValidationResult(
                "R-QTY-002",
                "unable_to_evaluate",
                "error",
                ("line_items", "total_quantity"),
                "no total quantity printed",
            )
        )
    elif not bad:
        observed = sum((i.quantity for i in items), Decimal("0"))
        results.append(
            ValidationResult(
                "R-QTY-002",
                "pass" if observed == printed else "fail",
                "error",
                ("line_items", "total_quantity"),
                f"{len(items)} quantities sum to {observed}, the total quantity says {printed}",
                str(observed),
                str(printed),
            )
        )
    return results


def _close(a: Decimal, b: Decimal, tolerance: Decimal) -> bool:
    return abs(a - b) <= tolerance


def _money(*values: object) -> bool:
    return all(isinstance(v, Decimal) for v in values)


def items_target(fields: dict[str, Field]) -> tuple[Decimal | None, str]:
    """What the line items must sum to (R-ARITH-001), and which field says so: the subtotal,
    else the total (less the tax, when the tax is not included)."""
    total, sub, tax = (fields[k].value for k in ("total", "subtotal", "tax"))
    if _money(sub):
        return sub, "subtotal"
    if not _money(total):
        return None, "total"
    included = any(c.tax_included for c in fields["tax"].candidates)
    return (total - tax if not included and _money(tax) else total), "total"


def _items_sum(items, sub, total, included, tax, tolerance) -> ValidationResult:
    amounts = [i.amount for i in items if i.amount is not None]
    target, name = (sub, "subtotal") if _money(sub) else (total, "total")
    unreadable = len(items) - len(amounts)
    if unreadable and _money(target):
        return ValidationResult(
            "R-ARITH-001",
            "unable_to_evaluate",
            "error",
            ("line_items", name),
            f"{unreadable} of {len(items)} item rows have no readable amount",
        )
    if not amounts or not _money(target):
        return ValidationResult(
            "R-ARITH-001",
            "unable_to_evaluate",
            "error",
            ("line_items", name),
            "no line items or no subtotal/total",
        )
    if name == "total" and not included and _money(tax):
        target = target - tax
    observed = sum(amounts, Decimal("0"))
    ok = _close(observed, target, tolerance)
    return ValidationResult(
        "R-ARITH-001",
        "pass" if ok else "fail",
        "error",
        ("line_items", name),
        f"{len(amounts)} line items sum to {observed}, {name} says {target}",
        str(observed),
        str(target),
    )


def _total(total, sub, tax, included, tolerance, adjustments=()) -> ValidationResult:
    """`adjustments`: (label, signed amount) printed between subtotal and total that are not
    fields: a service charge (+) or a discount (-) (docs/ACCURATE_LIGHT_DESIGN.md, fix 3)."""
    if not _money(total, sub):
        return ValidationResult(
            "R-ARITH-002",
            "unable_to_evaluate",
            "error",
            ("total", "subtotal", "tax"),
            "total or subtotal missing",
        )
    if included or not _money(tax):
        expected, how = sub, "subtotal (tax included or no tax)"
    else:
        expected, how = sub + tax, "subtotal + tax"
    for label, amount in adjustments:
        expected += amount
        how += f" {'+' if amount >= 0 else '-'} {label}"
    ok = _close(total, expected, tolerance)
    return ValidationResult(
        "R-ARITH-002",
        "pass" if ok else "fail",
        "error",
        ("total", "subtotal", "tax"),
        f"total should equal {how}",
        str(total),
        str(expected),
    )


def _items_arithmetic(items, tolerance) -> list[ValidationResult]:
    results = []
    for item in items:
        if item.quantity is None or item.unit_price is None or item.amount is None:
            continue
        if item.quantity_inferred:  # amount / unit price: checking it again proves nothing
            continue
        expected = (item.quantity * item.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
        ok = _close(item.amount, expected, tolerance)
        results.append(
            ValidationResult(
                "R-ARITH-003",
                "pass" if ok else "fail",
                "error",
                (f"line_items[{item.line_index}]",),
                f"{item.quantity} x {item.unit_price} for '{item.description}'",
                str(item.amount),
                str(expected),
            )
        )
    return results


def _tax_rate(candidates: Sequence[Candidate], total, sub, tax, included, tolerance):
    components = [c for c in candidates if c.label in ("cgst", "sgst", "igst") and c.rate]
    if len(components) >= 2:  # split GST: CGST 9% + SGST 9% is an 18% tax
        rates = {sum((c.rate for c in components), Decimal("0"))}
    else:
        rates = {c.rate for c in candidates if c.rate is not None}
    if len(rates) != 1 or not _money(tax):
        return None
    rate = rates.pop()
    if included and _money(total):
        expected = (total * rate / (100 + rate)).quantize(CENT, rounding=ROUND_HALF_UP)
        how = f"total x {rate} / (100 + {rate})"
    elif _money(sub):
        expected = (sub * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        how = f"subtotal x {rate} / 100"
    else:
        return ValidationResult(
            "R-TAX-001",
            "unable_to_evaluate",
            "warning",
            ("tax",),
            "no base amount for the printed rate",
        )
    ok = _close(tax, expected, tolerance)
    return ValidationResult(
        "R-TAX-001",
        "pass" if ok else "fail",
        "warning",
        ("tax",),
        f"tax should equal {how}",
        str(tax),
        str(expected),
    )


def _split_gst(candidates: Sequence[Candidate], tolerance) -> ValidationResult | None:
    cgst = [c.value for c in candidates if c.label == "cgst" and _money(c.value)]
    sgst = [c.value for c in candidates if c.label == "sgst" and _money(c.value)]
    if not cgst or not sgst:
        return None
    ok = _close(cgst[0], sgst[0], tolerance)
    return ValidationResult(
        "R-TAX-002",
        "pass" if ok else "fail",
        "error",
        ("tax",),
        "CGST and SGST are each half of the GST",
        str(cgst[0]),
        str(sgst[0]),
    )


def _paid(paid, total, tolerance) -> ValidationResult | None:
    if not _money(paid):
        return None
    if not _money(total):
        return ValidationResult(
            "R-PAY-001",
            "unable_to_evaluate",
            "warning",
            ("amount_paid", "total"),
            "no total to compare with",
        )
    if paid > total + tolerance:
        return ValidationResult(
            "R-PAY-001",
            "fail",
            "error",
            ("amount_paid", "total"),
            "paid more than the total",
            str(paid),
            str(total),
        )
    if not _close(paid, total, tolerance):
        # A partial payment is legitimate, but rare, and a misread digit in either amount looks
        # exactly like one: E14 had 37 wrong "amount paid" values accepted this way. A person
        # checks it; the total is never changed for it.
        return ValidationResult(
            "R-PAY-001",
            "fail",
            "warning",
            ("amount_paid", "total"),
            "partial payment: paid less than the total",
            str(paid),
            str(total),
        )
    return ValidationResult(
        "R-PAY-001",
        "pass",
        "warning",
        ("amount_paid", "total"),
        "paid in full",
        str(paid),
        str(total),
    )


def _date(date, today: dt.date) -> ValidationResult:
    if not isinstance(date, dt.date):
        return ValidationResult("R-DATE-001", "unable_to_evaluate", "error", ("date",), "no date")
    ok = dt.date(2000, 1, 1) <= date <= today + dt.timedelta(days=1)
    return ValidationResult(
        "R-DATE-001",
        "pass" if ok else "fail",
        "error",
        ("date",),
        "date must be between 2000-01-01 and tomorrow",
        date.isoformat(),
    )


def _due_date(date, due, net_days: int | None) -> list[ValidationResult]:
    if not isinstance(due, dt.date) or not isinstance(date, dt.date):
        return []
    fields = ("date", "due_date")
    results = [
        ValidationResult(
            "R-DATE-002",
            "pass" if due >= date else "fail",
            "error",
            fields,
            "the due date must not be before the date",
            due.isoformat(),
            date.isoformat(),
        )
    ]
    if net_days is not None:
        expected = date + dt.timedelta(days=net_days)
        results.append(
            ValidationResult(
                "R-DATE-003",
                "pass" if due == expected else "fail",
                "error",
                fields,
                f"payment terms Net {net_days}: due date = date + {net_days} days",
                due.isoformat(),
                expected.isoformat(),
            )
        )
    return results


def _required(fields: dict[str, Field], required: Sequence[str]) -> ValidationResult:
    absent = [k for k in required if fields[k].status in (Status.MISSING, Status.CONFLICT)]
    return ValidationResult(
        "R-REQ-001",
        "fail" if absent else "pass",
        "error",
        tuple(absent or required),  # blame only the absent fields, not every required one
        "missing or conflicting: " + ", ".join(absent) if absent else "required fields present",
    )
