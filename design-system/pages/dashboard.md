# Page: Overview (`/`)

Overrides MASTER where stated. Answers the blueprint's first two questions: what is happening
financially, and which documents need attention.

## Data (all real; `GET /v1/overview`, documind/reporting.py)

Every figure is over the **latest reading of each document part** (a document read again after
a settings change counts once), with **effective values** (a correction replaces the machine's
reading).

| Section | Source | What it says, and what it does not |
|---|---|---|
| Waiting for review | `states.needs_review + states.in_review` | links to Approvals |
| Approved / Rejected | `states.approved`, `states.rejected` | by a person |
| Accepted by the machine | `states.accepted` | nobody reviewed them: not "verified" |
| Problems | `states.failed + states.retake` | unreadable photos and failed files |
| Review turnaround | `turnaround.median_hours`, `p90_hours`, `decided` | from "read" to a person's approve/reject |
| Invoice totals | `money[]` with `kind = invoice` | per currency; columns by review state; `missing_total` said; retake totals marked unreliable. Never "payable", "paid" or "outstanding". |
| Receipts, credit notes | `money[]` with those kinds | separate tables, never added to invoices |
| Uploads, last 30 days | `daily[]` | documents uploaded per day |
| Due dates | `due_dates` | invoices whose printed due date has passed / is within 14 days. DocuMind does not know whether they were paid. |
| Needs attention | `GET /v1/extractions?latest=true&state=needs_review,in_review,retake,failed&limit=8` | links to each review page, with the reason (as on Approvals) |
| Recent activity | `GET /v1/events?limit=8` | who did what, on which document |
| Recent documents | `GET /v1/extractions?latest=true&limit=8` | |

## Layout

Top bar · metric cards (4–6, one row at ≥ 1280, 2 × n below) · two columns at ≥ 1024: left
"Invoice totals" + "Uploads" chart, right "Needs attention" + "Due dates" · then "Recent
activity" and "Recent documents". One column below 1024; cards 2 × n at 375.

## Not possible yet (documented, not faked)

Payments, outstanding payables, overdue *payments*, reconciliation status, trends by value:
they need the payments and ledger modules (`docs/financial-operations-architecture`).
