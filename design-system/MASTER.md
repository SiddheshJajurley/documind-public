# DocuMind design system (MASTER)

The source of truth for every DocuMind screen. Page files in `pages/` may override a rule here
for one screen; when they do, they say so. Tokens live in `src/documind/web/static/app.css`
(`:root` and the dark blocks): this file explains them, the CSS is what ships.

Inputs: the existing UI (live list, theme switch, logo loader), the ui-ux-pro-max design-system
search for "invoice document review operations tool, dense data" (it proposed a dark, dense,
data-first style with a mono face for figures; its landing-page pattern does not apply to a
work tool and was dropped), and the impeccable detector's findings on the old pages
(low-contrast muted text, the decorative pulsing dot, an `<img>` with no `src`).

**Product direction (2026-11-15, the user's "Frontend Product Blueprint"):** a financial
operations platform — enterprise SaaS, desktop-first, document-centric, AI-native. Light theme
by default. Product areas (Overview, Documents, Approvals, Vendors, Purchase orders, Payments,
Reconciliation, Accounting, Reports, AI workspace; Administration) arrive one at a time: **an
area appears in the navigation only when its backend exists.** Today that is Overview,
Documents, Approvals and the Audit log (§9). Financial safety, from the blueprint: extraction is
not verification, verification is not approval, approval is not payment; AI never bypasses
deterministic validation; payment always needs a person.

## 1. What DocuMind is, for design purposes

An operations tool. A reviewer opens it to clear a queue of documents the machine was not sure
about, one after another, often for an hour at a time; a manager opens it to see where things
stand. So:

- **Density over decoration.** Many values on screen at once, aligned, scannable.
- **The page image is the authority.** Every value should be traceable to where it was printed.
- **Calm.** No motion that is not feedback; no colour that is not a status.
- **Honest.** The UI never says more than the backend knows (section 6).

## 2. Hard constraints (do not break these)

| Constraint | Why | Consequence |
|---|---|---|
| Production CSP: `default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data: blob:` | `docker/prod/Caddyfile` | No inline `<style>`, no `style=""`, no inline `<script>`, no web fonts from a CDN, no external images. JS may only set CSS custom properties through CSSOM (`el.style.setProperty`). |
| No frontend framework, no build step | the static pages are served as-is by FastAPI (`/static`) | Plain ES2020 modules-free scripts, one per page, plus shared `session.js`, `theme.js`. |
| Server values are inserted as text, never HTML | XSS: OCR text is attacker-controlled | Always `el(tag, attrs, ...children)` / `textContent`; never `innerHTML`. |
| Writes carry `expected_version` | optimistic locking; 409 on conflict | Every write path handles `version_conflict` with a reload offer; nothing is silently retried. |
| Accounts mode | `DOCUMIND_AUTH=accounts` in production | Reviewers read and review; only admins delete. The UI hides what the role cannot do, and the server still refuses it. |

## 3. Tokens

### Colour

**Light is the default theme** (the blueprint); dark and system stay available in the switch.
Neutral greys `--g1`…`--g12` (light and dark sets), semantic aliases on top. The blueprint's
semantics map onto them: green = verified or done by a person / a rule passed, amber = needs
attention, red = failed or critical, blue = informational or interactive (`--accent`), grey =
neutral or unreviewed (`--none`, `--machine`).

| Token | Use |
|---|---|
| `--bg`, `--panel`, `--panel-2` | page, cards, inset areas |
| `--ink`, `--muted`, `--line` | text, secondary text, hairlines |
| `--accent`, `--accent-bg` | selection, focus, the active field. Never a status. |
| `--ok`, `--ok-bg`, `--ok-box` | a **person** checked or approved it, or a rule passed |
| `--warn`, `--warn-bg`, `--warn-box` | needs a look (machine doubt) |
| `--bad`, `--bad-bg`, `--bad-box` | a rule failed, a conflict, rejected |
| `--none`, `--none-bg` | missing / not evaluated / neutral |
| `--machine`, `--machine-bg` | **new:** a machine value with no doubt raised. Neutral-blue-grey, deliberately *not* green: green is kept for human confirmation and passed rules. |

Contrast: `--muted` on every surface must reach 4.5:1 (the old dark `#7b7b7b` failed at
4.2–4.46:1 on `--g2`/`--g3`; it is now `#959595`). Status text on its `-bg` reaches 4.5:1 in both
themes. Check with `npx impeccable detect http://127.0.0.1:<port>/` after any colour change.

### Type

- UI: system stack `"Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, sans-serif`.
  No web font: the CSP forbids a CDN, and a self-hosted font is not worth the weight for a tool.
- Values, amounts, IDs, timestamps: `--mono` (`ui-monospace, "Cascadia Mono", Consolas, monospace`)
  with `font-variant-numeric: tabular-nums`, so columns of figures align.
- Scale (px): 11.5 meta · 12.5 secondary · 13–14 body · 16 value input (prevents iOS zoom) ·
  20–22 the selected value · 28 page title. Weights 400 / 500 / 600 / 700.

### Space, shape, depth

- 4 px grid: 4, 6, 8, 10, 12, 14, 16, 20, 24, 32.
- Radius: 8 rows and inputs, 9–12 buttons, 13 cards (`--radius`), 16 frames.
- Depth is a heavier bottom border (cards, buttons), not shadows. The tactile primary button
  (face on a darker base) is the one deliberate hard shadow; impeccable's `hard-offset-shadow`
  advisory is waived for it.
- Motion: 120–250 ms, `--ease` (`cubic-bezier(.23,1,.32,1)`), only for feedback (hover, press,
  save). `prefers-reduced-motion` turns every animation off.

## 4. Breakpoints

Tested at **1440, 1024, 768, 375** px wide.

| Width | Layout rule |
|---|---|
| ≥ 1280 | full workspace: page viewer and side panel side by side, both scroll inside the viewport |
| 1024–1279 | same two columns, side panel min 340 px |
| 768–1023 | the sidebar folds into a menu button; the review workspace switches to tabs (Page / Fields / Checks / History) |
| < 768 | phone: monitoring and simple approvals. One column, 16 px gutters; tables become stacked rows; the review page shows the summary, the doubts and Approve/Reject, and leaves editing to a larger screen (it says so) |

No horizontal page scroll at any width (the page viewer scrolls inside itself when zoomed).

## 5. Components

| Component | Where | Notes |
|---|---|---|
| Sidebar | every page but sign-in | the product areas that exist (§9), with counts from the server; a rail of icons on the review page; a drawer below 1024 px |
| Top bar | every page | page title or document name, global search (file name, supplier, document number → Documents), who is signed in, theme switch |
| Metric card | Overview | a number, what it counts, its scope, and a link to the rows behind it |
| Financial table | Documents, Overview | right-aligned mono figures, currency beside every amount, a total per currency only |
| Pagination | lists | "1–50 of 630" + previous/next, from the server's `total` |
| Empty / loading / error | every list | one line that says what happened and what to do |
| Card / frame | everywhere | `.card` on `.frame` tint |
| Status pill | lists, field rows | text + colour, never colour alone |
| Field row | review | label · value (mono) · status pill · confidence; one button per row |
| Evidence box | page viewer | SVG rects in page pixels; dashed = label, solid = value |
| Evidence crop | review pop-out | the real pixels of the region, enlarged on a canvas |
| Readiness panel | review | blockers from the server (`review.blockers`), override checkboxes |
| Action bar | review | Approve (tactile) · Hold to reject (needs a note); sticky on small screens |
| Audit timeline | review, audit page | who, what, old → new, note, version, time |
| Live badge | lists | "Live" only while the SSE stream is open |
| Logo trace loader | waits | only for real waits (upload, queued, running) |

## 6. Honesty rules (the most important section)

0. **Money:** a sum is per currency and per document kind, and says which review state it
   covers. No figure is called paid, outstanding or payable: DocuMind does not track payments.
   A total from an unreadable photo is shown apart, as unreliable.

1. **Machine vs person.** A value the machine read with no doubt raised is labelled
   **"Read"** (machine colour), not "Confirmed". "Checked" / "Corrected" (ok colour) appear only
   when `review.fields[name]` exists, i.e. a person did it, and the row says who.
2. **Approved only when the server says** `review_status === "approved"`. The decision box shows
   what the *machine* decided (`result.decision.action`) and is labelled as the machine's.
3. **Confidence is shown as what it is:** the calibrated `confidence` number from the result,
   labelled "calibrated confidence", never turned into a verdict or a percentage bar that implies
   certainty. Fields without a number show nothing.
4. **Provenance is never simulated.** Boxes and crops are drawn only from `evidence[].bbox` on
   the stored `page.png`. A field with no evidence says "not found on the page"; an inferred
   field says "computed from …" with its `derived_from`. If there is no page image, say so.
5. **The server decides.** Approve is offered when `review.blockers` is empty (or every failed
   rule is overridden with a note); the server re-checks and its refusal text is shown verbatim.
6. **Nothing is hidden by a filter without a count.** Filters show how many items they keep.

## 7. Accessibility

WCAG 2.1 AA: 4.5:1 text contrast, visible `:focus-visible` ring (`--accent`, 2 px), every control
reachable by keyboard, `aria-pressed` on toggles, `role="status"` / `aria-live="polite"` on
messages, targets at least 32 px (44 px on touch layouts), labels on every input, and status
never by colour alone.

## 8. Checks before calling a screen done

- `npx impeccable detect http://127.0.0.1:<port>/<page>` on the running page: no anti-patterns
  (advisories explained or waived).
- Browser test at 1440 / 1024 / 768 / 375: no horizontal scroll, no console errors, no CSP
  violation (the browser test serves pages with the production CSP header and fails on any
  `securitypolicyviolation` event), the main task completes.
- Light and dark theme screenshots.
- Unit/integration tests for any API used for the first time.

## 9. Navigation (what exists today)

| Area | Route | Backend |
|---|---|---|
| Overview | `/` | `GET /v1/overview` (+ lists below) |
| Documents · All / Invoices / Receipts / Credit notes / Other | `/documents?kind=` | `GET /v1/extractions?latest=true&kind=&state=&q=&offset=` |
| Approvals | `/approvals` | the same list, `state=needs_review,in_review` |
| Administration · Audit log | `/audit` | `GET /v1/events` |
| A document | `/review/{id}` | the review workspace (pages/document-review.md) |

Not shown until their backend exists (design on `docs/financial-operations-architecture`):
Vendors, Purchase orders, Payments, Reconciliation, Accounting, Reports, AI workspace, Users and
roles, Approval policies, Integrations, Entities.
