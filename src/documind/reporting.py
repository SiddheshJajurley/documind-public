"""Read-only figures for the Overview and Documents pages (design-system/pages/dashboard.md).

Pure functions over rows the API has already loaded: no database here, so every rule is unit
tested on its own. The rules that keep the figures honest:

- One row per document part: only the latest extraction of each (document, part) counts, so a
  document read again after a settings change is not counted twice.
- Values are the effective ones (a reviewer's correction replaces the machine's reading).
- Money is never added across currencies, nor across document kinds (a credit note is not an
  invoice). A total with no stated currency is its own group, "not stated".
- Every money figure says which review state it is in; DocuMind tracks no payments, so nothing
  here is called "paid" or "outstanding".
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from documind import review as rv

# A summary row: everything the pages show about one document part, effective values only.
SUMMARY_FIELDS = ("supplier_name", "document_number", "date", "due_date", "currency", "total")
NO_CURRENCY = "not stated"


@dataclass(frozen=True)
class Row:
    """One latest extraction (one document part), as loaded by the API."""

    extraction_id: str
    document_id: str
    original_name: str | None
    status: str
    action: str | None
    review_status: str | None
    kind: str | None
    values: dict[str, str | None]  # effective values (rv.effective)
    created_at: dt.datetime  # when the document was uploaded (not when it was last read)
    finished_at: dt.datetime | None


def review_state(status: str, action: str | None, review_status: str | None) -> str:
    """Where a document part stands, in one word the pages filter on.

    processing · failed · approved · rejected · in_review (a person has started) ·
    needs_review (the machine sent it to review, nobody has started) · retake (the photo is
    unreadable) · accepted (the machine accepted it and nobody reviewed it).
    """
    if status in ("queued", "running"):
        return "processing"
    if status != "succeeded":
        return "failed"
    if review_status in ("approved", "rejected"):
        return review_status
    if review_status == "pending":
        return "in_review"
    if action == "retake_photo":
        return "retake"
    if action == "human_review":
        return "needs_review"
    return "accepted"


def summary_values(result: dict | None, reviewed: dict | None) -> dict[str, str | None]:
    if not result or "fields" not in result:
        return dict.fromkeys(SUMMARY_FIELDS)
    values = rv.effective(result, reviewed or {})
    return {name: values.get(name) for name in SUMMARY_FIELDS}


def open_reasons(reasons: list[str] | None, reviewed: dict | None) -> list[str]:
    """Why the machine sent this part to a person, without the reasons about a field ("total:…")
    that a reviewer has confirmed or corrected since."""
    return [r for r in reasons or [] if r.partition(":")[0] not in (reviewed or {})]


def _amount(text: str | None) -> Decimal | None:
    if text is None:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def money_totals(rows: list[Row]) -> list[dict]:
    """Sum of effective totals per (kind, currency, review state), succeeded parts only.

    `missing_total` counts the parts in the group with no readable total (left out of the sum,
    and said so)."""
    groups: dict[tuple, dict] = defaultdict(
        lambda: {"count": 0, "sum": Decimal("0"), "missing_total": 0}
    )
    for row in rows:
        if row.status != "succeeded":
            continue
        state = review_state(row.status, row.action, row.review_status)
        key = (row.kind or "unknown", row.values.get("currency") or NO_CURRENCY, state)
        group = groups[key]
        group["count"] += 1
        amount = _amount(row.values.get("total"))
        if amount is None:
            group["missing_total"] += 1
        else:
            group["sum"] += amount
    return [
        {
            "kind": kind,
            "currency": currency,
            "state": state,
            "count": g["count"],
            "sum": f"{g['sum']:.2f}",
            "missing_total": g["missing_total"],
        }  # fmt: skip
        for (kind, currency, state), g in sorted(groups.items())
    ]


def due_dates(rows: list[Row], today: dt.date, horizon_days: int = 14) -> dict:
    """Invoices by their printed due date (extracted, or as corrected). DocuMind does not track
    payments, so a passed due date says nothing about whether the invoice was paid."""
    passed, upcoming = [], []
    for row in rows:
        if row.status != "succeeded" or row.kind != "invoice" or row.review_status == "rejected":
            continue
        try:
            due = dt.date.fromisoformat(row.values.get("due_date") or "")
        except ValueError:
            continue
        item = {
            "extraction_id": row.extraction_id, "original_name": row.original_name,
            "supplier": row.values.get("supplier_name"), "total": row.values.get("total"),
            "currency": row.values.get("currency"), "due_date": due.isoformat(),
            "state": review_state(row.status, row.action, row.review_status),
        }  # fmt: skip
        if due < today:
            passed.append(item)
        elif due <= today + dt.timedelta(days=horizon_days):
            upcoming.append(item)
    upcoming.sort(key=lambda i: i["due_date"])
    passed.sort(key=lambda i: i["due_date"], reverse=True)
    return {"horizon_days": horizon_days, "passed_count": len(passed), "passed": passed[:10],
            "upcoming_count": len(upcoming), "upcoming": upcoming[:10]}  # fmt: skip


def daily_counts(rows: list[Row], today: dt.date, days: int = 30) -> list[dict]:
    """Documents uploaded per day for the last `days` days. A document read again later (new
    settings) is still counted once, on the day it was uploaded."""
    first = today - dt.timedelta(days=days - 1)
    uploaded = {r.document_id: r.created_at.date() for r in rows}
    counts = Counter(day for day in uploaded.values() if day >= first)
    dates = [first + dt.timedelta(days=k) for k in range(days)]
    return [{"date": d.isoformat(), "added": counts.get(d, 0)} for d in dates]


def turnaround(decisions: list[tuple[dt.datetime | None, dt.datetime]]) -> dict:
    """Hours from "read" (finished_at) to a person's approve/reject, over decided documents."""
    hours = [
        (done - read).total_seconds() / 3600 for read, done in decisions if read and done >= read
    ]
    if not hours:
        return {"decided": 0, "median_hours": None, "p90_hours": None}
    ordered = sorted(hours)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return {
        "decided": len(hours),
        "median_hours": round(statistics.median(hours), 2),
        "p90_hours": round(p90, 2),
    }


def overview(
    rows: list[Row], decisions: list[tuple[dt.datetime | None, dt.datetime]], today: dt.date
) -> dict:
    states = Counter(review_state(r.status, r.action, r.review_status) for r in rows)
    kinds = Counter((r.kind or "unknown") for r in rows if r.status == "succeeded")
    return {
        "as_of": today.isoformat(),
        "documents": len({r.document_id for r in rows}),
        "parts": len(rows),
        "states": dict(states),
        "kinds": dict(kinds),
        "money": money_totals(rows),
        "due_dates": due_dates(rows, today),
        "daily": daily_counts(rows, today),
        "turnaround": turnaround(decisions),
    }
