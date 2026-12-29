# Report: application shell, Overview, Documents, Approvals, Audit log (2026-11-15)

Branch `feat/app-shell` on top of `feat/ui-review-workspace` (PR #4, which sits on PR #5).
Phases 1–2 of the user's "Frontend Product Blueprint", plus the Phase 3 items that had a
backend (original-file download, phone mode). Not merged, not deployed.

## Status

| Item | Implemented | Unit | Integration (PostgreSQL) | Browser | Production |
|---|---|---|---|---|---|
| `GET /v1/overview` (documind/reporting.py) | yes | via static/unit suites | `test_app_shell_db.py` (figures exact on crafted rows) | Overview checks | no |
| `GET /v1/extractions` filters, search, pages | yes | | `test_app_shell_db.py` (incl. every state filter vs reporting.review_state, literal `%`/`_`) | Documents, Approvals | no |
| `GET /v1/events` | yes | | `test_app_shell_db.py` | Audit log | no |
| `GET /v1/documents/{id}/file` | yes | | `test_app_shell_db.py` (attachment, nosniff, 404) | review toolbar link | no |
| Accounts mode for the new reads | (existing middleware) | | 401 without session, 200 with session / API key | | no |
| Shell: sidebar, top bar, search, drawer, light default | yes | `test_web_static.py` | | 4 widths, light + dark | no |
| Overview, Documents, Approvals, Audit log pages | yes | `test_web_static.py` | | 4 widths | no |
| Review page: rail, download, phone mode | yes | | | 375 px check | no |

## Design decisions

- **Only built areas in the navigation:** Overview, Documents (All, Invoices, Receipts, Credit
  notes, Other), Approvals, Administration · Audit log. Vendors, payments, accounting and the
  rest stay out until their backend exists (design: `docs/financial-operations-architecture`).
- **Money honesty:** sums per document kind × currency × review state; "not stated" currency is
  its own group; a group with no readable total says "no total", not 0.00; unreadable-photo
  totals are greyed and labelled; nothing is called paid, payable or outstanding; due dates say
  DocuMind does not track payments. Only the latest reading of each document part counts.
- **Light theme by default** (dark and system stay in the switch).
- **Phone:** monitoring and simple approvals. The review page hides editing below 768 px and says
  so; approve/reject stay.
- **Chart:** one series, single hue (`--chart-bar`, validated with the dataviz validator: light
  `#185fa5`, dark `#4a90e2`), rounded tops, recessive grid, per-day tooltip (hover and keyboard),
  table view.

## Tests run (2026-11-15)

| Suite | Result |
|---|---|
| ruff check / format | clean |
| Unit `pytest tests/unit -m "not engine and not sandbox"` | 648 passed, 5 skipped |
| Integration (PostgreSQL, `documind_ui_test`): test_api_db, test_accounts, test_migrations_db, test_verification_api_db, test_app_shell_db | 76 passed |
| Browser `scripts/ui_browser_check.mjs --write --accounts` (Edge 156, production CSP) | 261/261 |
| impeccable on rendered snapshots (Overview, Documents, Audit; 1440 and 375) | flat type hierarchy fixed; left: one false positive (the 36 px menu button read as an "icon tile above the heading"), em-dash advisory (empty-cell placeholders), the intentional tactile-button shadow |

Screenshots: `var/ui-screens/overview-*.png`, `documents-*.png`, `audit-*.png`,
`review-375-*-phone.png` (local, not committed).

## Found and fixed on the way

- `defer` inside `create_app` is the job queue, shadowing SQLAlchemy's `defer`: an early
  version of the list endpoint enqueued two bogus jobs in the test copy (removed). The import is
  now `defer_column`, with a comment.
- "Uploaded per day" first counted a re-read as a new upload; it now uses the document's upload
  time, once per document.
- A global `.empty` class collided with empty field values (tall rows); renamed.

## Limitations and remaining work

- Overview is computed in Python over every latest reading on each request: fine at hundreds or
  thousands of documents; needs SQL aggregation or caching beyond that.
- Search covers file name, supplier and document number (not line items); no date-range filter.
- PDF page navigation needs per-page images (`page.png?page=`): not built.
- Phase 4–5 areas (vendors, POs, payments, reconciliation, accounting, reports, AI workspace,
  users and roles) need their backend first.
