# Page: document review workspace (`/review/{extraction_id}`)

Overrides MASTER where stated. Built first: it is where reviewers spend their time.

## Job

Clear one document: see what the machine read and where, fix or confirm what it doubted, then
approve or reject, and move to the next document that needs review. The common case is a
document with one to three doubtful fields; the page must make those obvious and fast.

## Data (all real, existing endpoints)

| Need | Source |
|---|---|
| status, version, review_status, machine decision, fields, line items, words, evidence boxes, calibrated confidence, checks, blockers | `GET /v1/extractions/{id}` (`result`, `review`) |
| page image the boxes refer to | `GET /v1/extractions/{id}/page.png` |
| file name, other parts of the same file | `GET /v1/documents/{document_id}` |
| audit trail | `GET /v1/extractions/{id}/events` |
| the review queue (previous / next needing review) | `GET /v1/extractions?limit=200`, filtered in the browser to `action == "human_review"` and not yet decided |
| correct / confirm a field | `PATCH /v1/extractions/{id}/fields/{name}` with `expected_version` |
| approve / reject | `POST /v1/extractions/{id}/approve` / `reject` |
| who is reviewing | `GET /v1/session` (accounts mode) or a typed name (dev mode) |
| wait while it is read | `GET /v1/extractions/stream` (SSE) |

## Layout

```
┌ header: brand · file name (part n of m) · queue position ‹ 3 of 41 › · who · theme ┐
├──────────────── page viewer ─────────────────┬────── side panel ──────────────────┤
│ toolbar: layers · zoom · how it was read     │ summary: machine decision, progress │
│                                              │   "2 need attention · 1 checked"   │
│   page.png + SVG evidence boxes              │ selected field (crop, value, why,  │
│                                              │   edit form)                       │
│                                              │ Needs attention ▸ field rows       │
│                                              │ Read by the machine ▸ field rows   │
│                                              │ Line items · Checks · History      │
│                                              ├────────────────────────────────────┤
│                                              │ action bar: readiness · Approve ·  │
│                                              │   Hold to reject                   │
└──────────────────────────────────────────────┴────────────────────────────────────┘
```

- ≥ 1024 px: two columns; the viewer and the side panel scroll independently; the action bar is
  pinned at the bottom of the side panel.
- < 1024 px: a tab bar (Page · Fields · Checks · History) switches one panel at a time; the
  action bar is fixed to the bottom of the screen. Selecting a field on the Page tab shows its
  card under the page.

## Field rows

`label · value (mono) · status pill · confidence`

| Pill | When | Colour |
|---|---|---|
| Fix | conflict, or a failed rule names this field | bad |
| Check | review reasons present (OCR doubt, unchecked number, inferred…) | warn |
| Missing | `status == "missing"` | none |
| Read | machine value, no reason raised | machine (not green) |
| Checked by {name} | `review.fields[name].state == "confirmed"` | ok |
| Corrected by {name} | `review.fields[name].state == "corrected"` | ok |

Rows that need attention (Fix, Check, Missing-and-required) come first, in their own group,
with a count. A field that a person has checked moves to the lower group.

## Interactions

- Click a row or a box on the page: select it (box highlighted, crop shown, row scrolled into
  view). Hover previews without changing the selection.
- `↑` / `↓` move the selection; `Enter` focuses the value input of the selected field; `Esc`
  clears; `[` / `]` previous / next document in the queue. Shortcuts never fire while typing.
- Confirming ("Machine value is right") and saving a correction are explicit buttons. No
  single-key write.
- After a save, the checks re-run on the server; the page updates without reloading the image.
- Approve: enabled when the server's blockers are empty after overrides; otherwise it is
  disabled and the readiness line lists what blocks it. The server re-checks.
- Reject: hold the button 0.9 s and give a note (server requires it).
- 409 `version_conflict`: "Someone changed this document since you opened it. Nothing of yours
  was saved." + Reload.
- After approve/reject: "Next document" button to the next in the queue.

## States

loading (logo loader) · queued / running (SSE, then fallback polling) · failed / rejected file
(error code and message) · no page image (said plainly, values still reviewable) · already
decided (read-only, says by whom from the audit trail) · no fields · no line items.

## Agreed with the verification backend (branch `feat/extraction-verification`, not built here)

Contract: `verification-api-contract.md` in the side-session notes folder, and
`docs/VERIFICATION_DESIGN.md` §7 on that branch. Endpoints arrive in its stages S2/S3, each
after the user's go-ahead. Build the UI only once they exist.

- `review.discrepancies`: `null` = no result yet; `[]` = checked, nothing found. Show
  "not checked" and "nothing found" differently. `review.verification {version, kinds}` says
  which kinds ran.
- Severity drives the pill: critical → Fix, warning → Check, info → a note only. Until S4,
  some `review.reasons` have no discrepancy: show both.
- **Keeping a doubted value is one action:** `PATCH … {confirm: true, note}` resolves every open
  critical discrepancy on that value. A note is required (422 `note_required`), so the "Machine
  value is right" button must ask for the note when the value has an open critical
  discrepancy. A correction makes the discrepancy disappear (it is recomputed).
- `POST …/discrepancies/{id}/resolve` (note required) is for document-level ones such as
  `items_unbalanced`. Ids contain ":"; send them `encodeURIComponent`-ed.
- Candidates are canonical values. Offer "Use this value" as an explicit click; never pre-fill
  a candidate, never call a vote "verified". Show OCR agreement, confidence and rule outcome as
  separate signals, never one percentage.
- `review.counts {critical|warning|info: {open, total}}` → progress ("2 of 5 resolved").
- Items: `review.items[]` with `reviewed[attr] = {value, state, by, at, note}` (same shape as
  `review.fields`); `line` on machine rows (null on added rows) links to evidence boxes.
  Writes: `PATCH …/items/{row}`, `POST …/items`.
- Evidence and crops gain `page` (0).
- The audit-version bug is fixed on that branch (2b5075a). Drop this branch's xfail
  `test_an_audit_event_records_the_version_it_produced` when the branches meet, and show the
  event version again in the history panel.

## Not possible with the current API (documented, not faked)

- **A server-side review queue.** The list endpoint returns the newest 200 extractions at most,
  with no filter; the queue shown is "needs review among the newest 200". Needed:
  `GET /v1/extractions?action=human_review&review_status=open&limit=&cursor=`.
- **Claiming a document** so two reviewers do not open the same one. Optimistic locking prevents
  lost writes, not duplicated effort. Needed: an assignee / lease.
- **Editing line items.** Only header fields have a write endpoint. Needed:
  `PATCH /v1/extractions/{id}/line_items/{line}`.
- **Undoing a check** (back to the machine value without calling it a correction). Needed: an
  `unconfirm` action in the audit vocabulary.
- **Multi-page images.** One `page.png` per extraction (the first page of its part). Needed:
  `page.png?page=n` and per-page evidence.
