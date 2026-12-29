---
name: documind-design
description: Use when designing, building, restyling, reviewing or testing any DocuMind web page (src/documind/web/static/*: the review workspace, document list, dashboard, audit trail, sign-in). Holds the project's hard constraints (production CSP, no framework, text-only DOM insertion, optimistic locking), the honesty rules for showing machine vs human status, the design tokens, and the test procedure at 1440/1024/768/375 px.
---

# DocuMind design

DocuMind's UI is plain static pages served by FastAPI from `src/documind/web/static/`
(`index.html/js`, `review.html/js`, `login.html/js`, `app.css`, shared `session.js`, `theme.js`,
`scroll-fade.js`, `logo-trace-loader.*`). They call the JSON API listed at the top of
`src/documind/api/app.py`. There is no framework and no build step.

## Read first

1. `design-system/MASTER.md` — tokens, components, breakpoints, honesty rules, checks.
2. `design-system/pages/<page>.md` — the page you are working on (overrides MASTER).
3. The API docstring at the top of `src/documind/api/app.py`, and `_extraction_json` at its end
   (the shape every page reads).

## Hard constraints

- **CSP** (`docker/prod/Caddyfile`): `style-src 'self'; script-src 'self'`. No inline `<style>`,
  no `style="…"` in HTML, no inline `<script>`, no CDN fonts or scripts. JS may set CSS custom
  properties via `node.style.setProperty("--x", v)` (CSSOM is allowed).
- **Text only:** every server value goes in with `el(tag, attrs, ...children)` or `textContent`.
  OCR text is attacker-controlled. Never `innerHTML`.
- **Writes** send `expected_version`; handle 409 `version_conflict` with a reload, never retry
  silently. Accounts mode: reviewers review, admins also delete; the server decides.
- **Do not touch** OCR thresholds, extraction algorithms, frozen benchmarks or fixtures, backup
  code, or production (`docker compose -p documind-prod`).

## Honesty rules (summary; full list in MASTER §6)

- Machine value with no doubt = **"Read"** (machine colour). **"Checked" / "Corrected"** only from
  `review.fields[name]`, with the person's name. **"Approved"** only from `review_status`.
- Confidence = the calibrated `confidence` number, labelled, never a verdict.
- Boxes and crops only from `evidence[].bbox` on `page.png`. If something is not provided by the
  API, write down the endpoint that would be needed (in the page file) instead of faking it.

## Workflow

1. Search design data when a choice is open (palette, type, pattern):
   `python .claude/skills/ui-ux-pro-max/scripts/search.py "<query>" --design-system -p DocuMind`
   or `--domain ux|color|typography`. Treat results as input, not orders: DocuMind is a work
   tool, not a landing page.
2. Build with the tokens in `app.css`. New colours become tokens in all three theme blocks
   (light `:root`, `[data-theme="dark"]`, and the `system` media block).
3. Run the server against a copy of the data, never the dev or production database:
   create `documind_ui` from a dump of the dev database, `admin migrate`, copy the blobs, then
   `python -m documind api --port 8078` with `DOCUMIND_DATABASE_URL` / `DOCUMIND_BLOB_DIR` set.
4. Detector on the rendered page: `npx impeccable detect http://127.0.0.1:8078/review/<id>`
   (exit 2 = findings). On this laptop the URL scan fails ("Failed to launch the browser
   process": Edge 156 never prints the DevTools URL it waits for), so snapshot the rendered DOM
   with playwright (`page.content()`, `/static/` → `static/`, scripts removed, the CSS copied
   beside it) and run `npx impeccable detect <file>.html`. Fix anti-patterns; explain or waive
   advisories (the tactile primary button's hard shadow is intentional).
5. Browser test: `node scripts/ui_browser_check.mjs --base http://127.0.0.1:8078
   --out var/ui-screens [--write] [--accounts http://127.0.0.1:8079]`, run from a folder that
   has `node_modules/playwright-core` **1.59 or newer** (1.49 cannot launch Edge 156). It drives
   the installed Edge with the production CSP injected, at 1440/1024/768/375, light and dark,
   and fails on console errors, CSP violations or horizontal scroll. `--write` (copy only; it
   refuses port 8077) checks a field, a 409 conflict and the reject-note guard; `--accounts`
   signs in with `DOCUMIND_UI_USER` / `DOCUMIND_UI_PASSWORD` (a test account on the copy).
6. Python tests for any API behaviour the page depends on: `pytest -m db tests/integration`.
7. Report what is implemented / unit-tested / integration-tested / browser-tested /
   production-verified, separately. Never claim a level that was not run.
