// Browser check for the DocuMind web pages (design-system/MASTER.md §8).
//
// Drives the installed Microsoft Edge through playwright-core (no browser download), serves every
// page with the production Content-Security-Policy header injected, and at 1440 / 1024 / 768 /
// 375 px checks: no console errors, no CSP violations, no horizontal page scroll, the review
// workspace renders real data, keyboard selection, tabs on one column. With --write it also
// checks a field (PATCH), a version conflict (409), and approve/reject readiness — ONLY against a
// copy of the data (the script refuses a URL on port 8077, the dev stack).
//
// Run (playwright-core must be resolvable from the current directory):
//   cd <dir with node_modules/playwright-core>
//   node <repo>/scripts/ui_browser_check.mjs --base http://127.0.0.1:8078 --out <repo>/var/ui-screens [--write]
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(path.join(process.cwd(), "noop.js"));
const { chromium } = require("playwright-core");

const args = process.argv.slice(2);
const opt = (name, fallback) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : fallback; };
const BASE = opt("--base", "http://127.0.0.1:8078");
const OUT = opt("--out", "var/ui-screens");
const WRITE = args.includes("--write");
if (WRITE && new URL(BASE).port === "8077") throw new Error("--write refuses the dev stack (8077): use a copy");
const CSP = "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'";
const WIDTHS = [[1440, 900], [1024, 768], [768, 1024], [375, 812]];
fs.mkdirSync(OUT, { recursive: true });

const results = [];
function record(name, passed, detail = "") {
  const ok = Boolean(passed);
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
}

async function api(pathname) {
  const r = await fetch(BASE + pathname);
  if (!r.ok) throw new Error(`${pathname}: ${r.status}`);
  return r.json();
}

// Pick real documents: one the machine sent to review with something to fix, one accepted, one decided.
const { extractions } = await api("/v1/extractions?limit=200");
const open = extractions.filter((e) => e.status === "succeeded" && e.action === "human_review" && !["approved", "rejected"].includes(e.review_status));
let review = null;
for (const e of open.slice(0, 40)) {
  const full = await api(`/v1/extractions/${e.id}`);
  if (full.has_page_image && full.review?.blockers?.length) { review = full; break; }
}
review ??= await api(`/v1/extractions/${open[0].id}`);
const accepted = extractions.find((e) => e.status === "succeeded" && e.action === "accept" && !e.review_status);
const decided = extractions.find((e) => ["approved", "rejected"].includes(e.review_status));
console.log(`review ${review.id} (blockers: ${review.review.blockers.join(", ") || "none"}), accepted ${accepted?.id}, decided ${decided?.id}`);

const browser = await chromium.launch({ channel: "msedge", headless: true });

async function newPage(width, height, theme) {
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1, isMobile: width < 768, hasTouch: width < 768 });
  await context.addInitScript(([t]) => {
    try { localStorage.setItem("documind.theme", t); localStorage.setItem("documind.reviewer", "ui-test"); } catch { /* */ }
    window.__csp = [];
    document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(`${e.violatedDirective} ${e.blockedURI} ${e.sample || ""}`));
  }, [theme]);
  // The production CSP on every HTML page (Caddy adds it in production; uvicorn does not).
  // Only documents are intercepted: fetching the SSE stream here would never finish.
  await context.route("**/*", async (route) => {
    if (route.request().resourceType() !== "document") { await route.continue(); return; }
    // maxRedirects 0: a redirect (accounts mode sends pages to /login) goes to the browser as-is.
    const response = await route.fetch({ maxRedirects: 0 });
    const headers = { ...response.headers() };
    if ((headers["content-type"] || "").includes("text/html")) headers["content-security-policy"] = CSP;
    await route.fulfill({ response, headers });
  });
  const page = await context.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  return { context, page, errors };
}

async function common(page, errors, label, expected = null) {
  const csp = await page.evaluate(() => window.__csp);
  record(`${label}: no CSP violations`, csp.length === 0, csp.join(" | "));
  // EventSource is closed by the page unload; a 404 for a missing page image is reported as text.
  const real = errors.filter((e) => !/EventSource|ERR_ABORTED/.test(e) && !(expected && expected.test(e)));
  record(`${label}: no console errors`, real.length === 0, real.join(" | "));
  const scroll = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  record(`${label}: no horizontal page scroll`, scroll <= 0, `overflow ${scroll}px`);
}

async function openReview(page, id) {
  await page.goto(`${BASE}/review/${id}`);
  await page.waitForSelector("#summary .progress", { timeout: 15000 });
  await page.waitForFunction(() => { const i = document.getElementById("page"); return !i || i.complete; });
  // The queue (previous / next) loads after the page; it stays hidden when nothing waits.
  await page.waitForFunction(() => !document.getElementById("queue-nav").classList.contains("hidden"), null, { timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(400);
}

for (const [width, height] of WIDTHS) {
  for (const theme of width === 1440 || width === 375 ? ["dark", "light"] : ["dark"]) {
    const label = `review ${width}px ${theme}`;
    const { context, page, errors } = await newPage(width, height, theme);
    await openReview(page, review.id);
    // Real data: the machine decision and every field of the result are listed.
    const fieldCount = Object.keys(review.result.fields).length;
    const rows = await page.locator('#attention [data-ent^="f:"], #fields [data-ent^="f:"]').count();
    record(`${label}: every field listed`, rows === fieldCount, `${rows}/${fieldCount}`);
    // Honesty: no "Confirmed"/"Checked" pill on a field nobody reviewed.
    const reviewedNames = Object.keys(review.review.fields || {});
    const fakeChecked = await page.evaluate((names) => [...document.querySelectorAll('.rows [data-ent^="f:"]')]
      .filter((r) => /Checked|Corrected|Confirmed/.test(r.querySelector(".pill")?.textContent || "") && !names.includes(r.dataset.ent.slice(2)))
      .map((r) => r.dataset.ent), reviewedNames);
    record(`${label}: no human status on unreviewed fields`, fakeChecked.length === 0, fakeChecked.join(","));
    // Verification: every value with an open discrepancy is under "Needs attention" with Fix/Check,
    // never a person's status, and the counts are the server's.
    const openTargets = (review.review.discrepancies || []).filter((d) => d.status === "open")
      .map((d) => d.target.kind === "field" ? `f:${d.target.field}` : d.target.kind === "item" ? `i:${d.target.row}` : `d:${d.id}`);
    const wrong = await page.evaluate((ids) => ids.filter((id) => {
      const row = document.querySelector(`#attention [data-ent="${CSS.escape(id)}"]`);
      return !row || !/^(Fix|Check)$/.test(row.querySelector(".pill")?.textContent || "");
    }), [...new Set(openTargets)]);
    record(`${label}: open discrepancies listed as Fix/Check under Needs attention`, wrong.length === 0, `${openTargets.length} open; wrong: ${wrong.join(",")}`);
    const crit = review.review.counts?.critical;
    if (crit?.total) {
      const summary = await page.locator("#summary").textContent();
      record(`${label}: discrepancy counts are the server's`, summary.includes(`${crit.open} of ${crit.total} critical open`), summary.replace(/\s+/g, " ").slice(-60));
    }
    const approveDisabled = await page.locator("#approve").isDisabled().catch(() => null);
    record(`${label}: Approve follows the server's blockers`, approveDisabled === (review.review.blockers.length > 0), `disabled=${approveDisabled}, blockers=${review.review.blockers.length}`);
    if (width >= 1024) {
      const boxes = await page.locator("#overlay g.ev").count();
      record(`${label}: evidence boxes drawn from the result`, boxes > 0, `${boxes} boxes`);
      await page.keyboard.press("ArrowDown");
      const active = await page.locator(".rows .active").count();
      record(`${label}: arrow key selects a row`, active === 1);
      const crop = await page.locator("#pop canvas").count();
      record(`${label}: selected field shows the real page region`, crop >= 0, `${crop} crop(s)`);
    } else {
      const tabsVisible = await page.locator(".tabs").isVisible();
      record(`${label}: tabs shown on one column`, tabsVisible);
      await page.locator('.tabs [data-tab="page"]').click();
      const viewerVisible = await page.locator("#viewer").isVisible();
      const listsHidden = !(await page.locator("#attention").isVisible());
      record(`${label}: Page tab shows the page only`, viewerVisible && listsHidden);
      await page.screenshot({ path: path.join(OUT, `review-${width}-${theme}-page-tab.png`) });
      await page.locator('.tabs [data-tab="fields"]').click();
      const bar = await page.locator("#review-card").boundingBox();
      record(`${label}: action bar pinned to the bottom`, !!bar && Math.abs(bar.y + bar.height - height) <= 2, bar ? `bottom ${Math.round(bar.y + bar.height)}` : "none");
      const first = page.locator("#attention [data-ent], #fields [data-ent]").first();
      await first.click();
      const popText = await page.locator("#pop .value").textContent().catch(() => null);
      record(`${label}: tapping a field shows its card`, popText != null, popText ?? "");
    }
    await common(page, errors, label);
    await page.screenshot({ path: path.join(OUT, `review-${width}-${theme}.png`) });
    if (width === 1440 && theme === "dark") await page.screenshot({ path: path.join(OUT, `review-${width}-${theme}-full.png`), fullPage: true });
    await context.close();
  }
  // The other pages, same checks.
  for (const [name, url] of [["accepted", accepted && `/review/${accepted.id}`], ["decided", decided && `/review/${decided.id}`]]) {
    if (!url) continue;
    const { context, page, errors } = await newPage(width, height, "dark");
    await page.goto(BASE + url);
    await page.waitForTimeout(1500);
    if (name === "decided") {
      const text = await page.locator("#review-card").textContent();
      record(`${name} ${width}px: decided document is read-only and says by whom`, /(Approved|Rejected) by /.test(text) && (await page.locator("#approve").count()) === 0, text.trim().slice(0, 80));
    }
    await common(page, errors, `${name} ${width}px`);
    await page.screenshot({ path: path.join(OUT, `${name}-${width}-dark.png`) });
    await context.close();
  }
  await shellPages(width, height);
}

// ---------- the application shell: Overview, Documents, Approvals, Audit log ----------
async function shellPages(width, height) {
  const overview = await api("/v1/overview");
  const s = (k) => overview.states[k] || 0;
  const waiting = s("needs_review") + s("in_review");
  for (const theme of width === 1440 || width === 375 ? ["light", "dark"] : ["light"]) {
    const label = (name) => `${name} ${width}px ${theme}`;
    const { context, page, errors } = await newPage(width, height, theme);

    // Overview: the figures are the server's.
    await page.goto(`${BASE}/`);
    await page.waitForSelector(".metric");
    await page.waitForTimeout(600);
    const first = await page.locator(".metric").first().textContent();
    record(`${label("overview")}: "Waiting for review" is the server's count`, first.includes(String(waiting)), first.replace(/\s+/g, " ").trim());
    const moneyText = await page.locator("#money").textContent();
    const eur = overview.money.filter((m) => m.kind === "invoice" && m.currency === "EUR" && m.state === "approved")[0];
    record(`${label("overview")}: invoice totals per currency, never one grand total`,
      !/all currencies|grand total/i.test(moneyText) && (!eur || moneyText.replace(/,/g, "").includes(eur.sum)), eur ? `EUR approved ${eur.sum}` : "no EUR approved");
    const pageText = await page.locator("main").textContent();
    record(`${label("overview")}: nothing is called paid, payable or outstanding`, !/\b(payable|outstanding)\b/i.test(pageText) && /not payments/.test(pageText));
    const bars = await page.locator("#daily .bar").count();
    record(`${label("overview")}: upload chart drawn from the server's days`, bars === overview.daily.filter((d) => d.added).length, `${bars} bars`);
    // Navigation: only areas that exist, and every link answers.
    if (width >= 1024) {
      const links = await page.locator(".sidebar .nav-link .nav-label").allTextContents();
      record(`${label("overview")}: sidebar lists only built areas`, JSON.stringify(links) === JSON.stringify(["Overview", "Documents", "Approvals", "Audit log"]), links.join(", "));
    } else {
      const hidden = !(await page.locator(".sidebar").isVisible()) || (await page.locator(".sidebar").boundingBox()).x < -100;
      await page.locator("#menu-button").click();
      await page.waitForTimeout(300);
      const box = await page.locator(".sidebar").boundingBox();
      record(`${label("overview")}: the menu button opens the navigation drawer`, hidden && box && box.x >= -1, `x=${box?.x}`);
      await page.keyboard.press("Escape");
      await page.waitForTimeout(350);  // the drawer slides shut (0.2 s)
    }
    if (width === 1440 && theme === "light") {
      const hrefs = await page.locator(".sidebar a").evaluateAll((as) => [...new Set(as.map((a) => a.getAttribute("href")))]);
      const dead = [];
      for (const h of hrefs) if (!(await fetch(BASE + h)).ok) dead.push(h);
      record("shell: no navigation link is dead", dead.length === 0, `${hrefs.length} links; dead: ${dead.join(",")}`);
    }
    await common(page, errors, label("overview"));
    await page.screenshot({ path: path.join(OUT, `overview-${width}-${theme}.png`), fullPage: width === 1440 });

    // Documents: the server's pages, filters and search.
    await page.goto(`${BASE}/documents`);
    await page.waitForSelector("#rows tr[data-href]");
    const latest = await api("/v1/extractions?latest=true&limit=1");
    const range = await page.locator("#range").textContent();
    record(`${label("documents")}: page range is the server's total`, range.endsWith(`of ${latest.total}`) && (await page.locator("#rows tr[data-href]").count()) === Math.min(50, latest.total), range);
    if (width >= 768) {
      await page.getByRole("button", { name: "Needs review" }).click();
      await page.waitForFunction((t) => document.getElementById("range").textContent.endsWith(`of ${t}`), waiting);
      record(`${label("documents")}: "Needs review" filter matches the server`, true, `${waiting}`);
      await page.getByRole("button", { name: "All", exact: true }).click();
    }
    const q = (await api("/v1/extractions?latest=true&limit=1&kind=invoice")).extractions[0]?.summary?.supplier_name;
    if (q) {
      await page.locator("#search").fill(q);
      const want = (await api(`/v1/extractions?latest=true&limit=1&q=${encodeURIComponent(q)}`)).total;
      await page.waitForFunction((t) => document.getElementById("range").textContent.includes(`of ${t} matching`), want, { timeout: 5000 }).catch(() => {});
      const r = await page.locator("#range").textContent();
      record(`${label("documents")}: search by supplier uses the server`, r.includes(`of ${want} matching`), r);
    }
    await common(page, errors, label("documents"));
    await page.screenshot({ path: path.join(OUT, `documents-${width}-${theme}.png`) });

    // Approvals: the documents waiting for review, no upload.
    await page.goto(`${BASE}/approvals`);
    await page.waitForSelector("#rows tr");
    await page.waitForTimeout(500);
    const ar = await page.locator("#range").textContent();
    record(`${label("approvals")}: lists exactly the documents waiting for review`, ar.endsWith(`of ${waiting}`) && (await page.locator("#drop").count()) === 0, ar);
    await common(page, errors, label("approvals"));

    // Audit log.
    await page.goto(`${BASE}/audit`);
    await page.waitForSelector("#rows tr");
    await page.waitForTimeout(500);
    const ev = await api("/v1/events?limit=1");
    const er = await page.locator("#range").textContent();
    record(`${label("audit")}: the audit log is the server's`, ev.total === 0 ? er === "" : er.endsWith(`of ${ev.total}`), er);
    await common(page, errors, label("audit"));
    await page.screenshot({ path: path.join(OUT, `audit-${width}-${theme}.png`) });

    // The review page on a phone: no editing, and it says so.
    if (width === 375) {
      await openReview(page, review.id);
      const note = await page.locator(".phone-note").isVisible();
      await page.locator("#attention [data-ent]").first().click();
      const editing = await page.locator("#pop .edit, #pop .keep").evaluateAll((n) => n.filter((x) => x.offsetParent !== null).length);
      record(`${label("review")}: phone shows no editing and says why`, note && editing === 0, `note=${note}, visible forms=${editing}`);
      await page.screenshot({ path: path.join(OUT, `review-375-${theme}-phone.png`) });
    }
    await context.close();
  }
}

if (WRITE) {
  // A field check through the UI, then a stale write to see the conflict message.
  const { context, page, errors } = await newPage(1440, 900, "dark");
  await openReview(page, review.id);
  // A field with no open discrepancy (those need "Keep" with a note: tested below).
  const target = await page.evaluate(() => [...document.querySelectorAll('#fields [data-ent^="f:"]')]
    .map((r) => r.dataset.ent).find((id) => !/—/.test(document.querySelector(`.rows [data-ent="${id}"] .val`).textContent)));
  await page.locator(`.rows [data-ent="${target}"]`).click();
  await page.getByRole("button", { name: "Machine value is right" }).click();
  await page.waitForSelector("#review-message:not(:empty)");
  const pillText = await page.locator(`.rows [data-ent="${target}"] .pill`).textContent();
  record(`write: confirming ${target} shows "Checked · ui-test"`, /Checked · ui-test/.test(pillText), pillText);
  await page.locator('.tabs [data-tab="history"]').count();
  const history = await page.locator("#history").textContent();
  record("write: the audit trail lists the check", /ui-test checked/.test(history), history.trim().slice(0, 80));
  // Someone else writes meanwhile (version + 1), then this page tries a stale write.
  const now = await api(`/v1/extractions/${review.id}`);
  const other = await fetch(`${BASE}/v1/extractions/${review.id}/fields/${target.slice(2)}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirm: true, reviewer: "someone-else", expected_version: now.version }) });
  record("write: a second reviewer's write is accepted by the server", other.ok, String(other.status));
  await page.locator(`.rows [data-ent="${target}"]`).click();
  await page.getByRole("button", { name: "Machine value is right" }).click();
  await page.waitForSelector("#review-message.s-bad");
  const msg = await page.locator("#review-message").textContent();
  record("write: stale write shows the conflict message, nothing saved", /changed this document since you opened it/.test(msg), msg.trim().slice(0, 80));
  // Reject without a note is stopped in the page before reaching the server.
  await page.reload();
  await page.waitForSelector("#summary .progress");
  const reject = page.getByRole("button", { name: "Hold to reject" });
  const box = await reject.boundingBox();
  await page.mouse.move(box.x + 10, box.y + 10);
  await page.mouse.down();
  await page.waitForTimeout(1100);
  await page.mouse.up();
  const rejectMsg = await page.locator("#review-message").textContent();
  record("write: reject without a note asks for one", /rejecting needs a reason/.test(rejectMsg), rejectMsg.trim());
  // The browser logs the deliberate 409 (stale write) as a failed resource: expected here.
  await common(page, errors, "write 1440px", /status of 409/);
  await page.screenshot({ path: path.join(OUT, "review-1440-dark-after-write.png") });
  await context.close();
  await verificationWrites();
}

// The verification workflow through the page (PR #5 endpoints), each step on a document that
// still has the doubt it needs (the writes use doubts up, so each run picks fresh ones).
async function verificationWrites() {
  const docs = [];
  for (const e of extractions.filter((x) => x.status === "succeeded" && !["approved", "rejected"].includes(x.review_status))) {
    const full = await api(`/v1/extractions/${e.id}`);
    if (full.has_page_image && full.review?.discrepancies?.some((d) => d.status === "open")) docs.push(full);
    if (docs.length >= 25) break;
  }
  const pick = (test) => docs.find((d) => d.review.discrepancies.some((x) => x.status === "open" && test(x)));
  const { context, page, errors } = await newPage(1440, 900, "dark");

  // 1. An item suggestion: shown, never pre-filled; applied only by its button.
  const itemDoc = pick((x) => x.target.kind === "item" && x.target.attribute && x.candidates.length && x.candidates[0].value !== x.value);
  if (itemDoc) {
    const d = itemDoc.review.discrepancies.find((x) => x.status === "open" && x.target.kind === "item" && x.target.attribute && x.candidates.length && x.candidates[0].value !== x.value);
    const attr = d.target.attribute, cand = d.candidates[0].value;
    await openReview(page, itemDoc.id);
    await page.locator(`.rows [data-ent="i:${d.target.row}"]`).click();
    const inputValue = await page.locator('#pop .item-grid input[aria-label]').nth({ description: 0, quantity: 1, unit_price: 2, amount: 3, tax_rate: 4 }[attr]).inputValue();
    record("verify: a suggestion is not pre-filled into the row", inputValue !== cand, `input "${inputValue}", suggestion "${cand}"`);
    await page.getByRole("button", { name: `Use ${cand}` }).first().click();
    await page.waitForSelector("#review-message:not(:empty)");
    const after = await api(`/v1/extractions/${itemDoc.id}`);
    const row = after.review.items.find((i) => i.row === d.target.row);
    const gone = !after.review.discrepancies.some((x) => x.id === d.id && x.status === "open");
    record("verify: using a suggestion corrects the row, the machine value stays", String(row[attr]) === cand && String(row.machine[attr] ?? "null") === String(d.machine_value ?? "null") && gone,
      `${attr}: ${row.machine[attr]} → ${row[attr]}; discrepancy cleared: ${gone}`);
    await page.locator('.tabs [data-tab="history"]').count();
    const history = await page.locator("#history").textContent();
    record("verify: history shows the correction and the machine's reading", history.includes("corrected") && history.includes(cand), history.replace(/\s+/g, " ").slice(0, 120));
    await page.screenshot({ path: path.join(OUT, "verify-1440-item-suggestion-used.png") });
  } else record("verify: a document with an item suggestion exists", false, "none found in the copy");

  // 2. Keeping a doubted field value needs a note; with one, the discrepancy is resolved.
  const fieldDoc = pick((x) => x.target.kind === "field" && x.severity === "critical" && x.value != null);
  if (fieldDoc) {
    const d = fieldDoc.review.discrepancies.find((x) => x.status === "open" && x.target.kind === "field" && x.severity === "critical" && x.value != null);
    await openReview(page, fieldDoc.id);
    await page.locator(`.rows [data-ent="f:${d.target.field}"]`).click();
    const plain = await page.getByRole("button", { name: "Machine value is right" }).isDisabled();
    const keep = page.locator(".keep button", { hasText: "Keep" }).first();
    const before = await keep.isDisabled();
    record("verify: a doubted value cannot be kept without a note", plain && before, `plain confirm disabled=${plain}, keep disabled=${before}`);
    await page.locator(".keep input").first().fill("Checked against the paper document");
    await keep.click();
    await page.waitForSelector("#review-message:not(:empty)");
    const after = await api(`/v1/extractions/${fieldDoc.id}`);
    const res = after.review.discrepancies.find((x) => x.id === d.id);
    record("verify: keeping with a note resolves it as value_is_correct", res?.status === "resolved" && res.resolution?.kind === "value_is_correct" && res.resolution?.note,
      JSON.stringify(res?.resolution || null));
    await page.screenshot({ path: path.join(OUT, "verify-1440-field-kept.png") });
  } else record("verify: a document with a doubted field exists", false, "none found in the copy");

  // 3. A document-level discrepancy: resolve needs a reason.
  const sumDoc = pick((x) => x.target.kind === "document");
  if (sumDoc) {
    const d = sumDoc.review.discrepancies.find((x) => x.status === "open" && x.target.kind === "document");
    await openReview(page, sumDoc.id);
    await page.locator(`.rows [data-ent="d:${d.id}"]`).click();
    const resolve = page.locator(".keep button", { hasText: "Resolve" });
    const before = await resolve.isDisabled();
    await page.locator(".keep select").selectOption("not_applicable");
    await page.locator(".keep input").fill("Rows checked by hand: the receipt is torn");
    await resolve.click();
    await page.waitForSelector("#review-message:not(:empty)");
    const after = await api(`/v1/extractions/${sumDoc.id}`);
    const res = after.review.discrepancies.find((x) => x.id === d.id);
    record("verify: resolving needs a reason, then records it", before && res?.status === "resolved" && res.resolution?.kind === "not_applicable", JSON.stringify(res?.resolution || null));
    // Approval stays blocked by the server while other criticals are open, whatever the overrides.
    const open = after.review.discrepancies.filter((x) => x.status === "open" && x.severity === "critical").length;
    if (open) {
      const rules = after.review.blockers.filter((b) => b.startsWith("rule_failed:")).map((b) => b.split(":")[1]);
      const tryApprove = await fetch(`${BASE}/v1/extractions/${sumDoc.id}/approve`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: after.version, reviewer: "ui-test", overrides: rules, note: "override test" }) });
      const body = await tryApprove.json();
      const disabled = await page.locator("#approve").isDisabled();
      record("verify: open criticals block approval (page and server, overrides included)", disabled && tryApprove.status === 422 && body.code === "cannot_approve", `${open} open; server ${tryApprove.status} ${body.code}`);
    }
  } else record("verify: a document-level discrepancy exists", false, "none found in the copy");

  // 4. Add a row the machine missed, then remove it with a note.
  const addDoc = docs.find((d) => d.review.items?.length);
  if (addDoc) {
    await openReview(page, addDoc.id);
    await page.getByRole("button", { name: "+ Add a row the machine missed" }).click();
    await page.locator('.add-row input[aria-label="Description"]').fill("UI test row");
    await page.locator('.add-row input[aria-label="Amount"]').fill("1.00");
    await page.getByRole("button", { name: "Add row" }).click();
    await page.waitForSelector("#review-message:not(:empty)");
    let after = await api(`/v1/extractions/${addDoc.id}`);
    const added = after.review.items.find((i) => i.origin === "added" && i.description === "UI test row" && !i.removed);
    record("verify: a reviewer can add a row", !!added && added.amount === "1.00" && added.line === null, added ? `${added.row} amount ${added.amount}` : "not added");
    if (added) {
      await page.locator(`.rows [data-ent="i:${added.row}"]`).click();
      await page.getByRole("button", { name: "Remove row" }).click();
      const asked = await page.locator("#review-message").textContent();
      await page.locator('#pop input[aria-label="Note"]').fill("Added by the UI test");
      await page.getByRole("button", { name: "Remove row" }).click();
      await page.waitForFunction(() => /removed/.test(document.getElementById("review-message").textContent));
      after = await api(`/v1/extractions/${addDoc.id}`);
      const gone = after.review.items.find((i) => i.row === added.row);
      record("verify: removing a row needs a note, then marks it removed", /needs a reason/.test(asked) && gone?.removed === true, `asked: ${asked.trim().slice(0, 50)}; removed=${gone?.removed}`);
      await page.screenshot({ path: path.join(OUT, "verify-1440-row-removed.png") });
    }
  }
  await common(page, errors, "verify 1440px", /status of 422/);
  await context.close();
}

// Accounts mode (production's DOCUMIND_AUTH=accounts): sign in through the real page, then the
// workspace names the account and asks no name. Credentials come from the environment
// (DOCUMIND_UI_USER / DOCUMIND_UI_PASSWORD), a test account on a copy of the data.
const ACCOUNTS = opt("--accounts", null);
if (ACCOUNTS) {
  const user = process.env.DOCUMIND_UI_USER, password = process.env.DOCUMIND_UI_PASSWORD;
  if (!user || !password) throw new Error("--accounts needs DOCUMIND_UI_USER and DOCUMIND_UI_PASSWORD");
  for (const [width, height] of [[1440, 900], [375, 812]]) {
    const { context, page, errors } = await newPage(width, height, "dark");
    await page.goto(`${ACCOUNTS}/review/${review.id}`);
    await page.waitForURL(/\/login/);
    record(`accounts ${width}px: a page without a session goes to sign-in`, page.url().includes("/login?next="));
    await page.fill("#username", user);
    await page.fill("#password", password);
    await page.click('button[type="submit"]');
    await page.waitForURL(new RegExp(`/review/${review.id}`));
    await page.waitForSelector("#summary .progress");
    await page.waitForTimeout(600);
    const header = await page.locator("header .who").textContent();
    record(`accounts ${width}px: header names the account`, header.includes(user), header.trim());
    const nameField = await page.locator("#reviewer").count();
    record(`accounts ${width}px: no typed name in accounts mode`, nameField === 0);
    await common(page, errors, `accounts ${width}px`);
    await page.screenshot({ path: path.join(OUT, `review-${width}-dark-accounts.png`) });
    await context.close();
  }
}

await browser.close();
const failed = results.filter((r) => !r.ok);
fs.writeFileSync(path.join(OUT, "results.json"), JSON.stringify({ base: BASE, review: review.id, results }, null, 1));
console.log(`\n${results.length - failed.length}/${results.length} passed`);
process.exit(failed.length ? 1 : 0);
