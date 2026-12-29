# Page: Documents (`/documents`) and Approvals (`/approvals`)

Overrides MASTER where stated. The current page (upload drop zone, batch upload, live list with
filters and search) works; the refresh is about density and the review status.

## Job

Upload documents, watch them being read, and find any document by name or state.

## Data (real only)

`GET /v1/extractions?limit=` (newest first, max 200), `GET /v1/extractions/stream` (SSE),
`POST /v1/documents` (upload).

## Columns

| Column | From | Notes |
|---|---|---|
| File | `original_name`, part n of m, pages | link to the review page |
| Status | `status` | Queued / Reading… / Read / Rejected / Failed |
| Machine decision | `action` | labelled as the machine's |
| Review | `review_status` | **new column**: Not started / In progress / Approved / Rejected — only from the server |
| Added | `created_at` | relative, exact on hover |

Filters (with counts): All · Needs review (machine said review, not decided) · Approved ·
Accepted by the machine · Problems. Search: file name (in the browser).

## Responsive

≥ 768: table. < 768: each row becomes a two-line card (name; pills + time); the media type
column is dropped.

## API (built on feat/app-shell)

`GET /v1/extractions?latest=true&kind=&state=&q=&limit=50&offset=` with `total` and a per-row
`summary` (supplier, document number, date, due date, currency, total: effective values) and
`state` (reporting.review_state). Approvals is this list with `state=needs_review,in_review`.
`reasons` says why the machine sent the row to a person, without
the reasons about a field that a reviewer has answered since (`reporting.open_reasons`).
Columns there: File, Type, Supplier, Date, Total, State, Why, Added. 50 rows per page.

## Audit log (`/audit`)

`GET /v1/events?reviewer=&action=&limit=&offset=` (built on feat/app-shell): every review action
across documents, newest first, with the document's name and a link; filters by reviewer and
action. Read-only. A date range filter is not built yet.
