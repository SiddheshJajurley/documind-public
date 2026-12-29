# Report: design skills, design system, and the review workspace (2026-11-15)

Branch `feat/ui-review-workspace` (worktree `Desktop\documind-ui`), one commit on top of
`origin/feat/live-list` (09aebe8: the live-list/theme/logo-loader work, migration 0007 on 0006,
itself on PR #2's `chore/ci-and-engineering-roadmap`). Not merged, not pushed, not deployed.
The first version sat on `origin/main` plus a copy of the uncommitted files; it is kept as
`backup/ui-review-workspace-on-main`. All tests below were re-run after the move.

## Status at a glance

| Item | Implemented | Unit-tested | Integration-tested | Browser-tested | Production-verified |
|---|---|---|---|---|---|
| Review workspace (`review.html/js`, `app.css`) | yes | static rules (`test_web_static.py`) | API contract it reads (`test_the_review_workspace_gets_every_key_it_reads`) | yes: 117 checks, 4 widths, 2 themes, dev + accounts mode, writes on a copy | **no** |
| Design tokens (contrast fix, `--machine` status colour, system font) | yes | token discipline tests | n/a | screenshots light + dark | no |
| Design skill + design system docs | yes | n/a | n/a | n/a | n/a |
| Dashboard | specified only (`pages/dashboard.md`) | – | – | – | – |
| Document list refresh | specified only (`pages/document-list.md`); the existing page passes the browser checks | – | – | yes (unchanged page) | – |
| Audit trail page | specified only (needs a new endpoint) | – | – | – | – |

## 1. Skills

| Skill | Version | Source | Installed to | How verified |
|---|---|---|---|---|
| impeccable | npm `impeccable@4.9.1` (skill 4.9.0, engine 0.1.23) | github.com/pbakaus/impeccable (npm `repository` matches; no install scripts) | `documind-ui\.claude\skills\impeccable`, `.claude\agents\impeccable-*.md` (project scope) | `npx impeccable install --providers=claude --scope=project --no-hooks --yes`; then the engine ran real scans (`detect` on the old static files: 8 anti-patterns; on the new rendered pages: 0, exit 0). **Hook not installed** on purpose: it runs outside model approval and downloads a binary on the first edit. |
| ui-ux-pro-max | npm `ui-ux-pro-max-cli@2.15.0` | github.com/nextlevelbuilder/ui-ux-pro-max-skill (README names this package; no install scripts) | `documind-ui\.claude\skills\{ui-ux-pro-max, design-system, design, brand, ui-styling, slides, banner-design}` | `npx ui-ux-pro-max-cli@2.15.0 init --ai claude --offline` (the README's `--dry-run` does not exist in 2.15.0: "unknown option"); then `search.py ... --design-system -p DocuMind` ran and returned a design system. |
| documind-design (new) | – | this repo | `.claude/skills/documind-design/SKILL.md` (tracked) | – |

Both third-party skills are project-scoped in the worktree and **not committed** (`.gitignore`).
Source of both repos was cloned and read before running anything.

Known tool issues: impeccable's URL scan cannot launch Edge 156 here ("Failed to launch the
browser process"; Edge never prints the DevTools URL it waits for, even outside the sandbox);
workaround in the skill (scan a rendered snapshot). playwright-core 1.49 cannot launch Edge 156;
1.59.1 can.

## 2. Frontend audit (before)

- Plain static pages, no framework; strict production CSP (`style-src 'self'; script-src 'self'`,
  no CDN). Good: text-only DOM insertion, optimistic locking, hold-to-reject, real evidence boxes.
- **Honesty problem:** a machine value with no doubt was labelled **"Confirmed"** in green, the
  same word and colour family as a person's check. Now "Read" in a neutral machine colour.
- Calibrated `confidence` was in every result but not shown.
- Fields were listed in a fixed order: the one or two that needed work were mixed in with the rest.
- Fixed-height pop-out (48 vh) squeezed the lists; no queue navigation; the approve button gave no
  reason when the server would refuse; the native date picker showed `12/11/2026` for a date
  printed `11/12/2026` (locale order).
- impeccable on the old files: low-contrast muted text (dark `#7b7b7b` 3.8–4.46:1; light
  `#838383` ≈ 3.8:1), decorative pulsing dots, an `<img>` with no `src`, "Inter" (never loaded).

## 3. Design decisions

- Keep the stack (static pages, CSP-safe). No framework, no web font (the CSP forbids a CDN).
- **Machine vs person vocabulary** (MASTER §6): Read / Check / Fix / Missing (machine) vs
  Checked · name / Corrected · name (person, from `review.fields`) vs Approved/Rejected (server).
- **Work first:** "Needs attention" group (failed rule, doubt, conflict, required-and-missing),
  sorted Fix → Missing → Check; the first is opened on load; after a save, the next one opens.
- **Inline field card** under its row (crop of the real page pixels, why, calibrated confidence,
  edit form). Hover only highlights, so nothing moves under the pointer.
- **Action bar** pinned under the side panel (fixed to the bottom on small screens) with a
  readiness line built from the server's `blockers` and the ticked overrides; Approve is disabled
  with the reason; the server still decides.
- **Queue:** ‹ n of N to review › and `[` `]`, from the list endpoint (newest 200 only — stated
  in a tooltip and in the page spec).
- One column below 1024 px with tabs (Page · Fields · Checks · History).
- Format hints from the server's parser (`YYYY-MM-DD`, `1234.56`, currency code) in a text input.

## 4. Screens and components

Implemented: the review workspace (`/review/{id}`) — header (file, part n of m, queue nav,
shortcuts, theme), page viewer (layers, zoom, evidence boxes), summary (machine decision, review
status, progress counts), field groups, inline field card, line items, checks (failures first,
expected vs read), machine reasons, audit history (newest first), action bar, approval receipt.

## 5. API used (all existing; nothing added or changed)

`GET /v1/extractions/{id}` · `GET /v1/extractions/{id}/page.png` · `GET /v1/documents/{id}` ·
`GET /v1/extractions/{id}/events` · `GET /v1/extractions?limit=200` (queue) ·
`GET /v1/extractions/stream` (wait while read) · `PATCH /v1/extractions/{id}/fields/{name}` ·
`POST .../approve` · `POST .../reject` · `GET /v1/session`.

Needed for the next steps (documented in the page files, not faked): server-side queue/filter/
count (`?action=&review_status=&cursor=`), claim/lease, line-item edit endpoint, unconfirm,
per-page images, a global events endpoint for the audit page.

## 6. Tests added and run (2026-11-15)

| Test | Kind | Result |
|---|---|---|
| `tests/unit/test_web_static.py` (16): CSP-safe HTML, no `innerHTML`/`eval`, referenced static files exist, every CSS variable defined, dark token blocks identical, "Read" not "Confirmed" | unit | 16 passed; against the old pages only the "Confirmed" test fails (sensitivity check) |
| Whole unit suite `pytest tests/unit -m "not engine and not sandbox"` | unit | 612 passed, 5 skipped (optional datasets/models) |
| `test_the_review_workspace_gets_every_key_it_reads` | integration (db) | passed |
| `test_an_audit_event_records_the_version_it_produced` | integration (db) | **xfail (strict)** — see Findings |
| `tests/integration/test_api_db.py` + `test_accounts.py` + `test_migrations_db.py` (own database `documind_ui_test`) | integration | 48 passed, 1 xfailed |
| `scripts/ui_browser_check.mjs --write --accounts` (Edge 156 headless, production CSP injected) | browser | **117/117 passed**: per width (1440, 1024, 768, 375) and theme: all fields listed, no human status on unreviewed fields, Approve follows blockers, evidence boxes, arrow-key selection, tabs + pinned action bar on one column, no console errors, no CSP violations, no horizontal scroll; decided doc read-only with "Approved by …"; writes: check a field → "Checked · ui-test" + history entry, stale write → conflict message, reject without note → asks for one; accounts mode: redirect to sign-in, header names the account, no typed-name field |
| impeccable on rendered snapshots (review 1440, 375; list 1440) | detector | 0 anti-patterns (exit 0); 1 advisory (intentional tactile button) |

Writes ran only against the database copy `documind_ui` (dump of the dev database) and a copy
of the blobs; dev (`documind`) and production were not written to.

Screenshots: `documind-ui\var\ui-screens\` (25 PNGs + `results.json`), e.g.
`review-1440-dark.png`, `review-1440-light.png`, `review-1024-dark.png`,
`review-768-dark-page-tab.png`, `review-375-light.png`, `review-1440-dark-after-write.png`,
`review-1440-dark-accounts.png`.

## 7. Findings outside the UI

- **Audit trail version off by one (backend bug, pre-existing):** `_write` in `api/app.py`
  stores `extraction.version + 1` *after* the `UPDATE` has already synced the new version into
  the object, so every review event records version + 1 (seen in the dev data copy: extraction at
  v2, its event at v3). Not fixed here (outside the UI brief); captured as a strict xfail test.
  The history panel no longer shows the event version.

## 8. Limitations

- Not production-verified; production runs an older commit.
- The queue is "needs review among the newest 200".
- Line items are read-only (no endpoint).
- Approve readiness is computed from the server's blockers plus ticked overrides; the server
  remains the authority (its refusal text is shown).
- Browser tests use one real review document plus one accepted and one decided; screenshots of
  other document types (multi-part PDFs, no page image) were not taken.
- Tested in Edge (Chromium) only; no Firefox/Safari.

## 9. Remaining work (in order)

1. Dashboard (`pages/dashboard.md`), then the document list refresh (`pages/document-list.md`),
   then the audit page (needs `GET /v1/events`).
2. Fix the audit-version bug in the backend (separate change), then remove the xfail.
3. The API additions listed in §5.
