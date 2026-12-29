// Review workspace (docs/REVIEW_PAGE_DESIGN.md, design-system/pages/document-review.md): the page
// image with a box around every word a field or line item used, linked both ways to the lists,
// and a pop-out with the real enlarged region. Boxes are SVG in page pixels (viewBox = the
// image's size), so they stay on the words at any zoom. Every value from the server is inserted
// as text, never as HTML.
//
// Honesty rules (design-system/MASTER.md §6): a machine value with no doubt is "Read", not
// "Confirmed"; "Checked"/"Corrected" only come from review.fields (a person); "Approved" only
// from review_status; boxes only from evidence[].bbox.
"use strict";

const ID = decodeURIComponent(location.pathname.split("/").pop());
const SVG = "http://www.w3.org/2000/svg";
const FIELD_NAMES = {
  supplier_name: "Supplier", document_number: "Document number", date: "Date",
  due_date: "Due date", currency: "Currency", subtotal: "Subtotal", tax: "Tax",
  total: "Total", amount_paid: "Amount paid",
  original_invoice_number: "Original invoice", order_reference: "Order reference",
  delivery_address: "Delivery address", total_quantity: "Total quantity",
};
const WORDS = {
  uncertain_ocr: "The OCR views did not all agree on this text",
  llm_value_failed_arithmetic: "The AI suggested an amount that does not add up, so it was removed",
  ocr_document_number_unchecked: "Read by OCR: confirm the number (no rule can check it)",
  required_field_missing: "Required, but not found on the page",
  pen_mark: "Something is drawn on or beside this value: check whether it was changed by hand",
  line_items_pen_mark: "Something is drawn over a line item",
  drawing_notes_on_page: "Someone drew or wrote on this PDF",
  field_conflict: "Different values were found: pick the right one",
  inferred_value: "Computed from other values, not printed",
  amount_format_uncertain: "The decimal point is unclear",
  line_items_unverified: "The line items do not add up to the subtotal (on a delivery note: the quantities to the total quantity)",
  line_items_absent: "A delivery note with no goods found",
  quantity_unreadable: "No quantity could be read on this row",
  printed_negative: "Printed as a negative amount: read as a credit",
  amount_unreadable: "No amount could be read on this row",
  amount_no_decimal_point: "No decimal point, while the other rows have cents: the point was probably missed when reading",
  amount_not_multiple_of_unit_price: "Amount ÷ unit price is not a whole number: probably misread",
  decimal_point_from_gap: "The decimal point was read as a space; the two parts were joined",
  unexpected_currency_symbol: "Only this row has a currency sign: maybe a misread digit",
  quantity_inferred: "Quantity computed as amount ÷ unit price",
  amount_reread: "Amount re-read from the photo; the items then add up",
  amount_chosen_by_sum: "The subtotal chose this reading over the first one",
  chosen_by_layout: "Chosen as the largest text at the top (no label)",
  quantity_line_repaired: "The quantity line was misread; the one reading that multiplies to the amount was used",
  quantity_line_unreadable: "A quantity line is printed here, but no reading of it adds up",
  numbers_unreadable: "Too many numbers could not be read",
  numbers_unreadable_but_confirmed_by_reread: "The first reading missed numbers; re-reading them made the totals add up",
  marginal_resolution: "The text is small: photograph closer",
  insufficient_resolution: "The text is too small to read: retake the photo",
  too_blurry: "The photo is too blurry to read: hold the phone still and retake it",
  multiple_documents: "More than one document in the photo",
  document_outline_not_found: "The edges of the paper were not found",
  document_cut_off: "The paper is cut off at the edge of the photo",
  unread_marks: "Some printed marks could not be read",
  currency_symbol_ambiguous: "Only “$” is printed: the currency cannot be told",
  uncertain_numbers: "Some numbers on the page could not be read with certainty",
};
// The checks in plain words (rule codes stay in the tooltip).
const RULES = {
  "R-ARITH-001": "Line items add up",
  "R-ARITH-002": "Total = subtotal + tax",
  "R-ARITH-003": "Quantity × price = amount",
  "R-TAX-001": "Tax matches the rate",
  "R-TAX-002": "CGST = SGST",
  "R-PAY-001": "Paid ≤ total",
  "R-DATE-001": "Date not in the future",
  "R-DATE-002": "Due date after the date",
  "R-DATE-003": "Due date = date + terms",
  "R-REQ-001": "Required fields present",
  "R-CRN-001": "Original invoice number looks right",
  "R-QTY-001": "Every quantity is a whole number",
  "R-QTY-002": "Quantities add up to the total quantity",
};
// Machine states. "ok" is the machine's own reading with no doubt raised: "Read", in the neutral
// machine colour. Green is kept for what a person did and for rules that passed.
const STATES = {
  ok: ["Read", "s-machine"], warn: ["Check", "s-warn"], bad: ["Fix", "s-bad"], none: ["Missing", "s-none"],
};
const DECISIONS = {
  accept: ["Accept", "s-machine"],
  human_review: ["Needs review", "s-warn"],
  retake_photo: ["Retake the photo", "s-bad"],
};
const PATHS = { text_layer: "Read from the PDF's text (exact)", scan_ocr: "Read by OCR (scanned PDF)", photo: "Read by OCR (photo, flattened)" };
// Human review (Stage 4.1, docs/PHASE4_DESIGN.md).
const REVIEWED = { confirmed: "Checked", corrected: "Corrected" };
const DECIDED = { approved: ["Approved", "s-ok"], rejected: ["Rejected", "s-bad"], pending: ["Review in progress", "s-warn"] };
// What the server accepts for each kind of field (review.parse_value).
const FORMAT_HINTS = {
  date: "YYYY-MM-DD", due_date: "YYYY-MM-DD", currency: "EUR, INR, USD…",
  subtotal: "1234.56", tax: "1234.56", total: "1234.56", amount_paid: "1234.56", total_quantity: "12",
};
const ACTIONS = {
  confirm_field: "checked", correct_field: "corrected", approve: "approved the document", reject: "rejected the document",
  confirm_item: "checked", correct_item: "corrected", add_item: "added", remove_item: "removed", restore_item: "restored",
  resolve_discrepancy: "resolved",
};
const CHANGES = new Set(["correct_field", "correct_item"]);
function stored(key) { try { return localStorage.getItem(key) || ""; } catch { return ""; } }
function store(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode */ } }
const ZOOMS = [50, 75, 100, 150, 200, 300];
const NARROW = window.matchMedia("(max-width: 1023px)");

// shown: the entity the pop-out was last built for, so hovering never rebuilds it (and never
// throws away a half-typed correction). order: entity ids in the order they are listed.
let data, img, entities = [], order = [], pinned = null, shown = null, zoom = 2;
let events = [];         // the audit trail, newest last
let queue = null;        // documents waiting for review (newest 200 only: see the page file)

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v; else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c ?? "")));
  return node;
}
function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}
function pill([text, cls]) { return el("span", { class: `pill ${cls}` }, text); }
function words(code) {
  if (code.startsWith("failed:")) return `Failed check: ${RULES[code.slice(7)] || code.slice(7)}`;
  if (RULES[code]) return `Failed check: ${RULES[code]}`;
  return WORDS[code] || code.replaceAll("_", " ");
}
function fieldName(name) { return FIELD_NAMES[name] || name; }
// The calibrated confidence as printed by the server, never rounded up to "1.00".
function confText(c) { return typeof c === "number" ? c.toFixed(3) : ""; }
function statePill(ent) {
  if (ent.item?.removed) return pill([`Removed${ent.item.removal?.by ? ` · ${ent.item.removal.by}` : ""}`, "s-none"]);
  if (ent.kind === "document") return pill(ent.state === "ok" ? ["Resolved", "s-ok"] : STATES[ent.state]);
  // An open discrepancy outranks an earlier check: the doubt is not settled, whoever looked.
  if (ent.doubt) return pill(STATES[ent.doubt]);
  if (ent.item?.origin === "added") return pill(["Added by a person", "s-ok"]);
  if (ent.reviewed) return pill([`${REVIEWED[ent.reviewed.state] || ent.reviewed.state} · ${ent.reviewed.by}`, "s-ok"]);
  return pill(STATES[ent.state]);
}
function when(iso) { return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }); }

// ---------- loading ----------
let waited = false;  // the document was still being read when the page opened
let loaded = false;  // rendered once: later wake-ups (stream event, safety timer) do nothing
let stream = null, safety = 0;
async function load() {
  if (loaded) return;
  await SESSION_READY;
  const response = await fetch(`/v1/extractions/${encodeURIComponent(ID)}`);
  const card = document.getElementById("status-card");
  const text = document.getElementById("status-text");
  if (!response.ok) {
    card.replaceChildren(el("p", {}, "No such extraction."), el("p", {}, el("a", { href: "/" }, "← Back to the documents")));
    return;
  }
  data = await response.json();
  if (loaded) return;
  if (data.status === "queued" || data.status === "running") {
    waited = true;
    text.textContent = data.status === "queued" ? "Waiting in the queue…" : `Reading the document… (attempt ${data.attempts})`;
    waitForChange();
    return;
  }
  loaded = true;
  stream?.close();
  clearTimeout(safety);
  if (data.status !== "succeeded") {
    card.replaceChildren(el("p", {}, data.status === "rejected" ? "The file was rejected." : "Processing failed."),
      el("p", { class: "muted" }, data.error ? `${data.error.code}: ${data.error.message}` : ""),
      el("p", {}, el("a", { href: "/" }, "← Back to the documents")));
    return;
  }
  // Only a wait gets the finishing animation: an already-read document opens at once.
  const loader = document.getElementById("status-loader");
  if (waited && loader) {
    text.textContent = "Done.";
    await new Promise((resolve) => { loader.addEventListener("done", resolve, { once: true }); loader.setAttribute("complete", ""); });
  }
  const docResponse = await fetch(`/v1/documents/${data.document_id}`);
  const doc = docResponse.ok ? await docResponse.json() : { original_name: "", extractions: [] };
  const name = document.getElementById("doc-name");
  name.replaceChildren(el("span", { class: "doc-title", title: doc.original_name || "" }, doc.original_name || "(no name)"));
  document.title = `${doc.original_name || "Review"} · DocuMind`;
  // Several documents in one file (Stage 6.1): this page shows one of them, and links the others.
  const where = [];
  if (data.parts > 1) where.push(`document ${data.part + 1} of ${data.parts}`);
  if (data.page_to && data.page_to > 1) where.push(`pages ${data.page_from}–${data.page_to}`);
  if (where.length) name.append(el("span", { class: "muted doc-part" }, where.join(" · ")));
  if (data.parts > 1) {
    // The other documents of the same file read with the same settings (not older readings).
    const siblings = doc.extractions.filter((e) => e.part !== data.part && e.config_sha256 === data.config_sha256)
      .sort((a, b) => a.part - b.part);
    for (const e of siblings) name.append(" ", el("a", { href: `/review/${e.id}`, class: "doc-part" }, `[${e.part + 1}]`));
  }
  render();
  loadQueue();
}

// While the document is being read, the server says when it changes (GET /v1/extractions/
// stream); without the stream, look again every 1.5 s. A slow safety check covers a missed event.
function waitForChange() {
  clearTimeout(safety);
  if (window.EventSource && !stream) {
    stream = new EventSource("/v1/extractions/stream");
    stream.addEventListener("change", (event) => { if (JSON.parse(event.data).id === ID) load(); });
    stream.addEventListener("error", () => { safety = setTimeout(load, 1500); });
  }
  safety = setTimeout(load, stream ? 15000 : 1500);
}

// ---------- the review queue: previous / next document that needs review ----------
// The list endpoint returns the newest 200 at most and cannot filter, so the queue is "needs
// review among the newest 200" (design-system/pages/document-review.md, "Not possible").
function open(e) {
  return e.status === "succeeded" && e.action === "human_review" && !["approved", "rejected"].includes(e.review_status);
}
async function loadQueue() {
  const response = await fetch("/v1/extractions?limit=200");
  if (!response.ok) return;
  queue = (await response.json()).extractions.filter(open);
  renderQueue();
}
function neighbours() {
  if (!queue) return { prev: null, next: null, at: -1 };
  const at = queue.findIndex((e) => e.id === ID);
  if (at < 0) return { prev: null, next: queue[0] || null, at };
  return { prev: queue[at - 1] || null, next: queue[at + 1] || null, at };
}
function renderQueue() {
  const nav = document.getElementById("queue-nav");
  if (!queue || (!queue.length)) { nav.classList.add("hidden"); return; }
  const { prev, next, at } = neighbours();
  nav.classList.remove("hidden");
  nav.title = "Documents the machine sent to review, among the newest 200";
  document.getElementById("queue-pos").textContent = at >= 0 ? `${at + 1} of ${queue.length} to review` : `${queue.length} to review`;
  for (const [id, target] of [["queue-prev", prev], ["queue-next", next]]) {
    const link = document.getElementById(id);
    if (target) { link.href = `/review/${target.id}`; link.removeAttribute("aria-disabled"); }
    else { link.removeAttribute("href"); link.setAttribute("aria-disabled", "true"); }
  }
}

// ---------- entities: one per field and per line item, each with all its words ----------
function fieldState(f) {
  if (f.status === "missing") return "none";
  const reasons = f.review.reasons;
  if (f.status === "conflict" || reasons.some((r) => r.startsWith("failed:"))) return "bad";
  return reasons.length ? "warn" : "ok";
}
function itemState(item, failedRows) {
  const suspect = ["amount_unreadable", "amount_not_multiple_of_unit_price", "amount_no_decimal_point", "quantity_unreadable"];
  if (item.notes.some((n) => suspect.includes(n))) return "bad";
  if (failedRows.has(item.line)) return "bad";
  return data.result.line_items_status === "verified" ? "ok" : "warn";
}
function checks() { return data.review?.checks || data.result.validation; }
function requiredMissing() {
  return new Set((data.review?.blockers || []).filter((b) => b.startsWith("required_field_missing:")).map((b) => b.split(":")[1]));
}
function buildEntities() {
  const r = data.result;
  const failedRows = new Set(checks().filter((v) => v.rule === "R-ARITH-003" && v.outcome === "fail")
    .map((v) => Number((v.fields[0].match(/\[(\d+)\]/) || [])[1])));
  // Fields named by a check that fails on the current values (re-run by the server after edits).
  const failing = new Set(checks().filter((c) => c.outcome === "fail" && c.rule !== "R-REQ-001").flatMap((c) => c.fields));
  const required = requiredMissing();
  entities = [];
  // The database (JSONB) does not keep key order: list fields in a fixed, readable order.
  const fixed = Object.keys(FIELD_NAMES);
  const names = Object.keys(r.fields).sort((a, b) => fixed.indexOf(a) - fixed.indexOf(b));
  for (const name of names) {
    const f = r.fields[name];
    const reviewed = data.review?.fields?.[name];
    let state = fieldState(f);
    if (state === "ok" && failing.has(name)) state = "bad";
    // An open discrepancy (verification) outranks the machine's own reasons; both are shown.
    const doubt = discrepancyState(discrepanciesOn("field", name));
    if (doubt && (state === "ok" || doubt === "bad")) state = doubt;
    // The effective value: the reviewer's if there is one, else the machine's.
    const ent = { id: `f:${name}`, kind: "field", name, title: fieldName(name), field: f,
      value: reviewed ? reviewed.value : f.value, reviewed, state, evidence: f.evidence,
      required: required.has(name), doubt };
    // A person's check settles the machine's reasons, but not an open discrepancy.
    ent.attention = !!doubt || (!reviewed && (state === "bad" || state === "warn" || (state === "none" && ent.required)));
    entities.push(ent);
  }
  const items = data.review?.items;
  if (items) {
    // Effective rows (the reviewer's values next to the machine's), from the verification API.
    // Evidence boxes come from the machine's row with the same printed line; added rows have none.
    for (const it of items) {
      const machine = it.line != null ? r.line_items.find((m) => m.line === it.line) : null;
      const doubt = discrepancyState(discrepanciesOn("item", it.row));
      const people = Object.values(it.reviewed || {});
      // Something is drawn over a cell of this row and nobody has checked that cell yet.
      const marked = (data.review.blockers || []).some((b) => b.startsWith(`pen_mark_unchecked:item:${it.row}:`));
      const read = machine ? itemState(machine, failedRows) : "ok";
      const state = doubt || (marked && read !== "bad" ? "warn" : read);
      entities.push({ id: `i:${it.row}`, kind: "item", title: it.description || `Row ${it.row}`, item: it, machine,
        value: it.amount ?? (it.quantity != null ? `qty ${it.quantity}` : null), doubt,
        reviewed: people.length && !doubt && !marked ? people[people.length - 1] : null, marked,
        state, attention: (!!doubt || marked) && !it.removed, evidence: machine?.evidence || [] });
    }
  } else {
    // No verification data (no result yet): the machine's rows, read-only.
    r.line_items.forEach((item, k) => {
      entities.push({ id: `i:${k}`, kind: "item", title: item.description, item, machine: item, legacy: true,
        // A delivery note's rows have quantities, not amounts (Stage 6.2).
        value: item.amount ?? (item.quantity != null ? `qty ${item.quantity}` : null),
        state: itemState(item, failedRows), evidence: item.evidence });
    });
  }
  // Document-level discrepancies (e.g. the rows do not add up to the subtotal): one entry each.
  for (const d of (discrepancies() || []).filter((x) => x.target.kind === "document")) {
    entities.push({ id: `d:${d.id}`, kind: "document", title: d.code === "items_unbalanced" ? "Line items vs subtotal" : d.message,
      discrepancy: d, value: null, state: d.status === "open" ? (d.severity === "critical" ? "bad" : "warn") : "ok",
      attention: d.status === "open", evidence: d.evidence || [] });
  }
}

// ---------- drawing ----------
function render() {
  const main = document.getElementById("main");
  main.replaceChildren(document.getElementById("review-template").content.cloneNode(true));
  document.getElementById("path").textContent = PATHS[data.result.source?.path] || "";
  document.getElementById("download").href = `/v1/documents/${encodeURIComponent(data.document_id)}/file`;
  buildEntities();
  renderAll();
  // The image is made here, not in the template: an <img> with no src would show as broken.
  img = el("img", { id: "page", alt: "The page that was read" });
  document.getElementById("stage").prepend(img);
  img.addEventListener("load", drawOverlay, { once: true });
  img.addEventListener("error", () => {
    document.getElementById("viewer").replaceChildren(el("p", { class: "muted empty-page" },
      "No page image is stored for this extraction (it was processed before images were kept), so no boxes can be drawn. The values can still be reviewed."));
  }, { once: true });
  if (data.has_page_image) img.src = `/v1/extractions/${encodeURIComponent(ID)}/page.png`;
  else img.dispatchEvent(new Event("error"));
  wireToolbar();
  wireTabs();
  if (!NARROW.matches) scrollFade(document.getElementById("side-scroll"));
  // Open on the first field that needs a look, so the reviewer starts where the work is.
  const first = document.querySelector("#attention [data-ent]")?.dataset.ent;
  if (first && !NARROW.matches) pin(first, false);
}

function renderAll() {
  renderSummary();
  renderDecision();
  renderReview();
  renderChecks();
  renderLists();
  renderHistory();
}

// What was drawn on the PDF after it was printed (text_layer_check, ADR-0080). A line item's cell
// is named "item:<line>:<column>".
const MARKS = { crossed: "Crossed out", beside: "Written or drawn", ink: "Drawn note", free_text: "Typed note",
  strike_out: "Struck out", squiggly: "Underlined note", caret: "Inserted note" };
function penMarks() { return data.result.source?.text_layer_check?.mark_boxes || []; }
function marksOn(ent) {
  return penMarks().filter((m) => m.fields.some((f) => f.startsWith("item:")
    ? ent.machine && String(ent.machine.line) === f.split(":")[1] : ent.kind === "field" && ent.name === f));
}

// Where a mark's label goes: the first side of its box where it covers no printed word and no
// other mark (right, left, below, above); on the right if every side is taken.
function labelSpot(p, width, size, taken) {
  const gap = 0.4 * size, middle = p.y + p.h / 2 - size / 2, left = Math.max(0, p.x + p.w - width);
  const spots = [{ x: p.x + p.w + gap, y: middle }, { x: p.x - gap - width, y: middle },
    { x: left, y: p.y + p.h + gap }, { x: left, y: p.y - gap - size }];
  const free = (s) => s.x >= 0 && s.y >= 0 && s.x + width <= img.naturalWidth && s.y + size <= img.naturalHeight
    && !taken.some((t) => t.x < s.x + width && s.x < t.x + t.w && t.y < s.y + size && s.y < t.y + t.h);
  return spots.find(free) || spots[0];
}

function px(b) {
  const W = img.naturalWidth, H = img.naturalHeight;
  return { x: b.x0 * W, y: b.y0 * H, w: (b.x1 - b.x0) * W, h: (b.y1 - b.y0) * H };
}

function drawOverlay() {
  const overlay = document.getElementById("overlay");
  overlay.setAttribute("viewBox", `0 0 ${img.naturalWidth} ${img.naturalHeight}`);
  overlay.replaceChildren();
  // On by default: every word that was read gets a faint outline, so text that was *not* read
  // (no outline) stands out, and so does text that was read but used by no field.
  const wordsLayer = svg("g", { class: "words", "data-layer": "words" });
  const doubtLayer = svg("g", { class: "doubt", "data-layer": "doubt" });
  for (const w of data.result.words || []) {
    const p = px(w.bbox);
    const box = { x: p.x, y: p.y, width: Math.max(p.w, 1), height: Math.max(p.h, 1) };
    wordsLayer.append(svg("rect", box));
    if (w.ocr_agreement < 0.75) doubtLayer.append(svg("rect", box));
  }
  overlay.append(doubtLayer, wordsLayer);
  // Under the evidence boxes, so a value inside a mark can still be clicked.
  const pen = svg("g", { class: "pen", "data-layer": "pen" });
  const size = img.naturalWidth / 75;
  const taken = [...(data.result.words || []), ...penMarks()].map((w) => px(w.bbox));
  for (const m of penMarks()) {
    const p = px(m.bbox), name = MARKS[m.kind] || m.kind, width = 0.6 * size * name.length;
    const spot = labelSpot(p, width, size, taken);
    taken.push({ ...spot, w: width, h: size });
    const ent = entities.find((e) => marksOn(e).includes(m));
    const g = svg("g");
    const title = svg("title"), text = svg("text", { x: spot.x, y: spot.y + 0.85 * size, "font-size": size });
    title.textContent = `${name}${ent ? `: ${ent.title}` : ""}`;
    text.textContent = name;
    g.append(title, svg("rect", { x: p.x, y: p.y, width: Math.max(p.w, 1), height: Math.max(p.h, 1), rx: 4 }), text);
    if (ent) g.addEventListener("click", (event) => { event.stopPropagation(); pin(ent.id, false); });
    pen.append(g);
  }
  document.getElementById("pen-toggle").classList.toggle("hidden", !penMarks().length);
  overlay.append(pen);
  const evidence = svg("g", { "data-layer": "evidence" });
  for (const ent of entities) {
    if (!ent.evidence.length) continue;
    const st = ent.reviewed && !ent.doubt ? "done" : ent.state;
    const g = svg("g", { class: `ev st-${st}`, "data-ent": ent.id, tabindex: "-1" });
    const title = svg("title");
    title.textContent = `${ent.title}: ${ent.value ?? "(none)"}`;
    g.append(title);
    for (const e of ent.evidence) {
      const p = px(e.bbox), pad = Math.max(2, p.h * 0.12);
      g.append(svg("rect", { x: p.x - pad, y: p.y - pad, width: p.w + 2 * pad, height: p.h + 2 * pad,
        rx: 3, class: e.role }));
    }
    const label = ent.evidence.find((e) => e.role === "label");
    const value = ent.evidence.find((e) => e.role === "value");
    if (label && value) {
      const a = px(label.bbox), b = px(value.bbox);
      g.append(svg("line", { x1: a.x + a.w, y1: a.y + a.h / 2, x2: b.x, y2: b.y + b.h / 2 }));
    }
    g.addEventListener("mouseenter", () => preview(ent.id));
    g.addEventListener("mouseleave", () => preview(null));
    g.addEventListener("click", (event) => { event.stopPropagation(); pin(ent.id, false); });
    evidence.append(g);
  }
  overlay.append(evidence);
  // The layer buttons' current state (a redraw after a save must not turn a layer back on).
  for (const button of document.querySelectorAll("button[data-layer]")) {
    overlay.querySelector(`g[data-layer="${button.dataset.layer}"]`)?.classList.toggle("hidden", button.getAttribute("aria-pressed") !== "true");
  }
  overlay.onclick = () => pin(null);  // drawn again after every save: one handler, not one per draw
  if (pinned) reopen();
}

// The open field's card again (after a save, or once the image has loaded for the crop).
function reopen() {
  activate(pinned);
  showPop(entities.find((e) => e.id === pinned));
}

// ---------- side panel ----------
function renderSummary() {
  const box = document.getElementById("summary");
  const fields = entities.filter((e) => e.kind === "field");
  // Attention counts everything listed under "Needs attention" (fields, rows, document issues);
  // checked / read are about the header fields.
  const attention = entities.filter((e) => e.attention).length;
  const checked = fields.filter((e) => e.reviewed && !e.attention).length;
  const read = fields.filter((e) => !e.reviewed && !e.attention).length;
  const machine = DECISIONS[data.result.decision.action] || [data.result.decision.action, "s-none"];
  const status = DECIDED[data.review_status] || ["Not started", "s-none"];
  box.replaceChildren(
    el("div", { class: "summary-line" },
      el("span", { class: "muted small" }, "Machine"), pill(machine),
      el("span", { class: "muted small" }, "Review"), pill(status)),
    el("p", { class: "progress" },
      el("strong", {}, String(attention)), attention === 1 ? " needs attention · " : " need attention · ",
      el("strong", {}, String(checked)), checked === 1 ? " field checked by a person · " : " fields checked by a person · ",
      el("strong", {}, String(read)), read === 1 ? " field read by the machine" : " fields read by the machine"),
  );
  // Verification counts from the server: what is open of what was found, per severity.
  const counts = data.review?.counts;
  if (discrepancies() === null) {
    box.append(el("p", { class: "progress muted" }, "Verification: not run (no result)."));
  } else if (counts) {
    const parts = Object.entries(counts).filter(([, c]) => c.total)
      .map(([sev, c]) => `${c.open} of ${c.total} ${sev} open`);
    box.append(el("p", { class: "progress" }, el("span", { class: "muted" }, "Verification: "),
      parts.length ? parts.join(" · ") : "no discrepancies found"));
  }
  const tab = document.getElementById("tab-attention");
  if (tab) tab.textContent = attention ? String(attention) : "";
  const failed = checks().filter((c) => c.outcome === "fail").length;
  const tabFailed = document.getElementById("tab-failed");
  if (tabFailed) tabFailed.textContent = failed ? String(failed) : "";
}

function renderDecision() {
  const d = data.result.decision;
  const box = document.getElementById("decision");
  const [text, cls] = DECISIONS[d.action] || [d.action, "s-none"];
  box.className = `decision card`;
  box.replaceChildren(el("h2", {}, "Why the machine said ", pill([text, cls])));
  if (!d.reasons.length) { box.append(el("p", { class: "muted flush small" }, "No reason given: every value passed.")); return; }
  const list = el("ul", { class: "reason-list" });
  for (const reason of d.reasons) {
    const [who, code] = reason.includes(":") && !reason.startsWith("R-") ? reason.split(/:(.+)/) : [null, reason];
    list.append(el("li", {}, who ? `${fieldName(who)}: ${words(code)}` : words(code.replace(/:fail$/, ""))));
  }
  box.append(list);
}

function renderChecks() {
  const box = document.getElementById("checks");
  box.replaceChildren();
  const label = { pass: "Pass", fail: "Fail", unable_to_evaluate: "Not checked" };
  const cls = { pass: "s-ok", fail: "s-bad" };
  // On the effective values: re-run by the server after every correction. Failures first.
  const rank = { fail: 0, unable_to_evaluate: 1, pass: 2 };
  const sorted = [...checks()].sort((a, b) => (rank[a.outcome] ?? 1) - (rank[b.outcome] ?? 1));
  for (const v of sorted) {
    const detail = v.expected != null ? `expected ${v.expected}, read ${v.observed ?? "?"}` : v.message;
    const row = el("div", { class: "check", title: `${v.rule}: ${v.message}` },
      pill([label[v.outcome] || v.outcome, cls[v.outcome] || "s-none"]),
      el("span", { class: "check-name" }, RULES[v.rule] || v.rule),
      el("span", { class: "muted small check-detail" }, v.outcome === "pass" ? "" : detail));
    const ids = v.fields.flatMap((f) => f === "line_items" || f.startsWith("line_items[")
      ? entities.filter((e) => e.kind === "item").map((e) => e.id) : [`f:${f}`]);
    row.addEventListener("mouseenter", () => activateMany(ids));
    row.addEventListener("mouseleave", () => preview(null));
    box.append(row);
  }
  if (!sorted.length) box.append(el("p", { class: "muted flush" }, "No checks apply to this document."));
}

function fieldRow(ent) {
  const conf = confText(ent.field.confidence);
  return el("button", { "data-ent": ent.id, type: "button", "aria-label": `${ent.title}: ${ent.value ?? "no value"}` },
    el("span", { class: "name" }, ent.title, ent.required && ent.value == null ? el("span", { class: "req", title: "Required to approve" }, " *") : ""),
    el("span", { class: `val${ent.value == null ? " val-none" : ""}` }, ent.value ?? "—"),
    el("span", { class: "conf", title: conf ? "Calibrated confidence of the machine's reading" : "" }, ent.reviewed ? "" : conf),
    statePill(ent));
}

function renderLists() {
  const attention = document.getElementById("attention");
  const fields = document.getElementById("fields");
  const items = document.getElementById("items");
  attention.replaceChildren();
  fields.replaceChildren();
  items.replaceChildren();
  const listed = [];
  // Fields, rows and document-level issues that need work, worst first (page order within).
  const rank = { bad: 0, none: 1, warn: 2 };
  const urgent = entities.filter((e) => e.attention).sort((a, b) => rank[a.state] - rank[b.state]);
  for (const ent of urgent) { attention.append(rowFor(ent)); listed.push(ent); }
  for (const ent of entities.filter((e) => e.kind === "field" && !e.attention)) { fields.append(fieldRow(ent)); listed.push(ent); }
  document.getElementById("attention-count").textContent = String(urgent.length);
  document.getElementById("fields-count").textContent = String(listed.length - urgent.length);
  if (!urgent.length) {
    const none = discrepancies() === null ? "Not checked by the verification rules." : "Nothing left that the machine doubted.";
    attention.append(el("p", { class: "muted flush small" }, none));
  }
  for (const ent of entities.filter((e) => e.kind === "item" && !e.attention)) { items.append(itemRow(ent)); listed.push(ent); }
  document.querySelector(".add-row")?.remove();  // rebuilt with the list after every save
  const add = addRowControl();
  if (add) items.after(add);
  for (const row of document.querySelectorAll(".rows [data-ent]")) {
    row.addEventListener("mouseenter", () => preview(row.dataset.ent));
    row.addEventListener("mouseleave", () => preview(null));
    row.addEventListener("click", () => pin(row.dataset.ent, true));
  }
  order = listed.map((e) => e.id);
  const status = data.result.line_items_status;
  const statusText = { verified: "add up", unverified: "do not add up", absent: "none found" }[status] || status;
  const rows = entities.filter((e) => e.kind === "item");
  const live = rows.filter((e) => !e.item.removed).length;
  document.getElementById("items-title").replaceChildren(el("span", {}, "Line items"),
    el("span", { class: "muted small" }, `${live} · machine: ${statusText}${rows.some((e) => e.attention) ? ` · ${rows.filter((e) => e.attention).length} in Needs attention` : ""}`));
  if (!rows.length) items.append(el("p", { class: "muted flush small" }, "No line items were found."));
}

function itemRow(ent) {
  const it = ent.item;
  return el("button", { "data-ent": ent.id, type: "button", class: it.removed ? "removed" : "", "aria-label": `Row ${it.description || ""}: ${it.amount ?? "no amount"}` },
    el("span", { class: "val" }, it.description || "—"),
    el("span", { class: "num" }, it.quantity == null ? "" : `${it.quantity}${it.quantity_inferred ? "*" : ""}`),
    el("span", { class: "num" }, it.unit_price ?? ""),
    el("span", { class: "num" }, it.amount ?? (it.quantity != null ? "" : "?")), statePill(ent));
}
function documentRow(ent) {
  return el("button", { "data-ent": ent.id, type: "button", "aria-label": ent.title },
    el("span", { class: "name" }, ent.title), el("span", { class: "val doc-msg" }, ent.discrepancy.message), el("span", {}), statePill(ent));
}
function rowFor(ent) {
  return ent.kind === "field" ? fieldRow(ent) : ent.kind === "item" ? itemRow(ent) : documentRow(ent);
}

// ---------- selection ----------
function activateMany(ids) {
  const set = new Set(ids);
  document.querySelectorAll("[data-ent]").forEach((n) => n.classList.toggle("active", set.has(n.dataset.ent)));
  document.getElementById("overlay")?.classList.toggle("dim", set.size > 0);
}
// Highlighting (hover) never changes the layout: the field card opens only on a click, under
// its row, so nothing moves under the pointer.
function activate(id) { activateMany(id ? [id] : []); }
function preview(id) {
  if (NARROW.matches) return;  // touch layouts: a tap selects, there is no hover
  activate(pinned || id);
}
function pin(id, scroll) {
  pinned = id;
  activate(id);
  if (!id) { resetPop(); return; }
  if (id !== shown) showPop(entities.find((e) => e.id === id));
  // One column: a box tapped on the Page tab opens the field on the Fields tab.
  if (NARROW.matches && document.getElementById("review")?.dataset.tab === "page") setTab("fields");
  revealPop();
  if (scroll) scrollToEntity(id);
}
// Bring the open row and its card into view: inside the side panel on two columns (the window
// never scrolls there), in the window on one column.
function revealPop() {
  const pop = popNode();
  const row = pop.previousElementSibling;
  if (!row || pop.classList.contains("hidden")) return;
  if (NARROW.matches) { row.scrollIntoView({ block: "start", behavior: "smooth" }); return; }
  const box = document.getElementById("side-scroll");
  const r = row.getBoundingClientRect(), p = pop.getBoundingClientRect(), b = box.getBoundingClientRect();
  if (r.top < b.top) box.scrollTop -= b.top - r.top + 8;
  else if (p.bottom > b.bottom) box.scrollTop += Math.min(p.bottom - b.bottom + 8, r.top - b.top - 8);
}

function scrollToEntity(id) {
  const g = document.querySelector(`#overlay [data-ent="${CSS.escape(id)}"]`);
  if (!g) return;
  const viewer = document.getElementById("viewer");
  const r = g.getBoundingClientRect(), v = viewer.getBoundingClientRect();
  if (!v.height) return;  // the page tab is hidden (one column)
  viewer.scrollBy({ top: r.top - v.top - v.height / 3, left: r.left - v.left - v.width / 3, behavior: "smooth" });
}
// The field card: one node, moved under whichever row is open (lists are rebuilt after every
// save, so it is kept here rather than looked up).
let popEl = null;
function popNode() {
  popEl ??= el("div", { class: "pop hidden", id: "pop", "aria-live": "polite" });
  return popEl;
}
function resetPop() {
  shown = null;
  popNode().classList.add("hidden");
  popNode().remove();
}

function showPop(ent) {
  shown = ent.id;
  const pop = popNode();
  pop.replaceChildren();
  pop.classList.remove("hidden");
  document.querySelector(`.rows [data-ent="${CSS.escape(ent.id)}"]`)?.after(pop);
  if (ent.kind === "document") { pop.append(...documentCard(ent)); return; }
  if (ent.evidence.length && img?.complete && img.naturalWidth) pop.append(crop(ent));
  else if (!ent.evidence.length) {
    pop.append(el("p", { class: "muted small" }, ent.kind === "field" && ent.field.status === "inferred"
      ? "Not printed on the page: computed from other values." : "Not found on the page: no region to show."));
  }
  pop.append(el("div", { class: "value" }, ent.value ?? "—"));
  const facts = [];
  const read = ent.evidence.filter((e) => e.role !== "label" && e.role !== "rate");
  if (read.length) facts.push(`Printed “${read.map((e) => e.text).join(" ")}”`);
  const agreements = read.map((e) => e.ocr_agreement).filter((a) => typeof a === "number");
  if (agreements.length) facts.push(`lowest OCR agreement ${Math.min(...agreements).toFixed(2)}`);
  const readBy = [...new Set(ent.evidence.map((e) => e.read_by).filter(Boolean))].join(", ");
  if (readBy) facts.push(readBy);
  if (ent.kind === "field" && typeof ent.field.confidence === "number") facts.push(`calibrated confidence ${confText(ent.field.confidence)}`);
  if (facts.length) pop.append(el("div", { class: "muted why" }, facts.join(" · ")));
  const notes = [];
  if (ent.kind === "field") {
    const f = ent.field;
    for (const r of f.review.reasons) notes.push(words(r));
    for (const n of f.notes) if (WORDS[n]) notes.push(words(n));
    if (f.rate != null) notes.push(`Printed rate: ${f.rate}%`);
    if (f.confirmed_by.length) notes.push(`Agrees with: ${f.confirmed_by.map((r) => RULES[r] || r).join(", ")}`);
    if (f.status === "conflict") for (const c of f.candidates) notes.push(`Candidate: ${c.value ?? c.raw_text} (“${c.label}”)`);
    if (f.status === "inferred" && f.derived_from.length) notes.push(`Computed from ${f.derived_from.map(fieldName).join(", ")}`);
  } else {
    // The machine's own notes on the printed row (the effective row may differ: see below).
    const m = ent.machine;
    if (m) {
      if (m.quantity != null) notes.push(`Machine: ${m.quantity}${m.quantity_inferred ? " (inferred)" : ""} × ${m.unit_price ?? "?"} = ${m.amount ?? "?"}`);
      for (const n of m.notes || []) notes.push(words(n));
      if (ent.marked) notes.push(words("pen_mark"));
      const reread = data.result.item_reread?.rows.find((r) => r.line === m.line);
      if (reread) notes.push(`Re-read: ${reread.readings.map((t) => `“${t}”`).join(", ")} → vote ${reread.vote ?? "none"}`);
    }
  }
  if (notes.length) pop.append(el("ul", {}, ...notes.map((n) => el("li", {}, n))));
  if (ent.kind === "item" && !ent.legacy) { pop.append(...itemCard(ent)); return; }
  if (ent.kind === "field") {
    const discs = fieldDiscrepancies(ent);
    if (discs) pop.append(discs);
    if (ent.reviewed) {
      const r = ent.reviewed;
      const line = el("p", { class: "muted why" }, `${REVIEWED[r.state]} by ${r.by}${r.at ? ` · ${when(r.at)}` : ""}`);
      if (r.state === "corrected") line.append(" · the machine read ", el("span", { class: "was" }, ent.field.value ?? "nothing"));
      if (r.note) line.append(` · “${r.note}”`);
      pop.append(line);
    }
    if (editable()) pop.append(editForm(ent));
  }
}

// ---------- review: correct, confirm, approve, reject (Stage 4.1) ----------
function editable() { return data.review && !["approved", "rejected"].includes(data.review_status); }

function editForm(ent) {
  const form = el("form", { class: "edit" });
  // Plain text in the server's own format: a native date picker shows the browser's locale order
  // (12/11/2026 for a date printed 11/12/2026), which invites the very misreading under review.
  const input = el("input", { class: "value-input", "aria-label": `${ent.title} value`, type: "text",
    value: ent.value ?? "", autocomplete: "off", spellcheck: "false", placeholder: FORMAT_HINTS[ent.name] || "" });
  const note = el("input", { placeholder: "Note (optional)", "aria-label": "Note", maxlength: "2000" });
  const confirm = el("button", { type: "button" }, "Machine value is right");
  const save = el("button", { type: "submit", class: "primary" }, "Save correction");
  if (ent.field.value == null) { confirm.disabled = true; confirm.title = "The machine found no value to confirm"; }
  // While a critical discrepancy is open, keeping the value needs a note: that is done from the
  // discrepancy's own "Keep" form above, so this shortcut is off.
  if (openOf(discrepanciesOn("field", ent.name), "critical").length) {
    confirm.disabled = true;
    confirm.title = "A critical discrepancy is open: use “Keep” above, with a note";
  }
  confirm.addEventListener("click", () => saveField(ent.name, { confirm: true, note: note.value || null }));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    saveField(ent.name, { value: input.value, note: note.value || null });
  });
  form.append(input, note, el("div", { class: "buttons" }, confirm, save));
  return form;
}

async function write(method, url, body) {
  const headers = { "Content-Type": "application/json" };
  const key = SESSION.auth === "accounts" ? "" : stored("documind.apiKey");
  if (key) headers["X-API-Key"] = key;
  let response;
  try {
    response = await fetch(url, { method, headers, body: JSON.stringify(body) });
  } catch {
    return { ok: false, status: 0, json: { title: "No connection", detail: "nothing was saved; try again" } };
  }
  const json = await response.json().catch(() => ({}));
  if (response.status === 401 && SESSION.auth === "accounts") { signIn(); return { ok: false, status: 401, json }; }
  if (response.status === 401) {
    const entered = prompt("This server needs an API key for reviews:");
    if (entered) { store("documind.apiKey", entered); return write(method, url, body); }
  }
  return { ok: response.ok, status: response.status, json };
}

function reviewerName() {
  if (SESSION.auth === "accounts") return SESSION.username;  // the server records the account
  const name = (document.getElementById("reviewer")?.value || stored("documind.reviewer")).trim();
  if (!name) {
    message("Type your name first (bottom of the panel).", "s-warn");
    document.getElementById("reviewer")?.focus();
    return null;
  }
  store("documind.reviewer", name);
  return name;
}

let busy = false;
async function saveField(name, change) {
  const reviewer = reviewerName();
  if (!reviewer || busy) return;
  busy = true;
  const result = await write("PATCH", `/v1/extractions/${encodeURIComponent(ID)}/fields/${name}`,
    { ...change, reviewer, expected_version: data.version });
  busy = false;
  if (!result.ok) { problem(result); return; }
  data = result.json;
  refresh(`${fieldName(name)} saved.`);
  const val = document.querySelector(`.rows [data-ent="f:${CSS.escape(name)}"] .val`);
  if (val) scramble(val, val.textContent);
  // Move on to the next field that still needs attention.
  const next = entities.find((e) => e.attention);
  if (next && !NARROW.matches) pin(next.id, true);
}

// The saved value settles into place through a short scramble, so the change is easy to spot.
const GLYPHS = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789#%&";
function scramble(node, text) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  node.classList.add("scrambling");
  let frame = 0;
  const frames = 14;
  const step = () => {
    frame += 1;
    const settled = Math.floor((frame / frames) * text.length);
    node.textContent = [...text].map((c, i) => (i < settled || c === " " ? c : GLYPHS[Math.floor(Math.random() * GLYPHS.length)])).join("");
    if (frame < frames) requestAnimationFrame(step);
    else { node.textContent = text; node.classList.remove("scrambling"); }
  };
  requestAnimationFrame(step);
}

function overrides() { return [...document.querySelectorAll(".overrides input:checked")].map((box) => box.value); }
function noteText() { return (document.getElementById("decision-note")?.value || "").trim(); }

async function decide(kind) {
  const reviewer = reviewerName();
  if (!reviewer || busy) return;
  const note = noteText() || null;
  if (kind === "reject" && !note) {
    message("Write why in the note first: rejecting needs a reason.", "s-warn");
    document.getElementById("decision-note")?.focus();
    return;
  }
  busy = true;
  const result = await write("POST", `/v1/extractions/${encodeURIComponent(ID)}/${kind}`,
    { reviewer, expected_version: data.version, overrides: overrides(), note });
  busy = false;
  if (!result.ok) { problem(result); return; }
  data = result.json;
  await loadEvents();
  refresh(kind === "approve" ? "Approved." : "Rejected.");
  if (kind === "approve") printReceipt(reviewer);
}

// Approving prints a small receipt of what was approved (the server's values) into the bar.
function printReceipt(reviewer) {
  const card = document.getElementById("review-card");
  if (!card) return;
  const value = (name) => entities.find((e) => e.id === `f:${name}`)?.value ?? "—";
  const line = (label, text) => el("div", { class: "line" }, el("span", {}, label), el("span", {}, text));
  const total = value("total");
  const receipt = el("div", { class: "receipt", role: "img", "aria-label": "Approval receipt" },
    el("h3", {}, "DOCUMIND · APPROVED"),
    line("Supplier", value("supplier_name")),
    line("Number", value("document_number")),
    line("Date", value("date")),
    el("hr"),
    line("Total", total === "—" ? total : `${value("currency") === "—" ? "" : `${value("currency")} `}${total}`),
    line("By", reviewer),
    el("div", { class: "stamp" }, "✓ APPROVED"));
  card.append(el("div", { class: "receipt-slot" }, receipt));
}

function problem(result) {
  const p = result.json;
  if (result.status === 409 && p.code === "version_conflict") {
    const reload = el("button", { type: "button" }, "Reload");
    reload.addEventListener("click", () => location.reload());
    message(el("span", {}, "Someone changed this document since you opened it. Nothing of yours was saved. ", reload), "s-bad");
  } else {
    message(`${p.title || "Error"}${p.detail ? `: ${p.detail}` : ""}`, "s-bad");
  }
}

function message(content, cls = "s-ok") {
  const box = document.getElementById("review-message");
  if (box) { box.className = `message ${cls}`; box.replaceChildren(content); }
}

// After a write: everything that depends on the effective values, without reloading the image.
function refresh(text) {
  buildEntities();
  renderAll();
  if (img?.complete && img.naturalWidth) drawOverlay();
  else if (pinned) reopen();  // the values changed: build the card again
  message(text);
}

// What still blocks approval: the server's blockers, minus failed rules ticked as accepted.
const NOTES_UNCHECKED = "drawing_notes_unchecked";  // ticked as looked at; needs no note
function readiness() {
  const ticked = new Set(overrides());
  const left = (data.review?.blockers || []).filter((b) => !(b.startsWith("rule_failed:") && ticked.has(b.split(":")[1]))
    && !(b === NOTES_UNCHECKED && ticked.has(b)));
  const needsNote = [...ticked].some((t) => t !== NOTES_UNCHECKED) && !noteText();
  return { left, needsNote, ready: !left.length && !needsNote };
}
function blockerText(b) {
  const [kind, what] = b.split(/:(.+)/);
  if (kind === "required_field_missing") return `${fieldName(what)} is required`;
  if (kind === "pen_mark_unchecked") {
    const row = what.startsWith("item:") && entities.find((e) => e.id === `i:${what.split(":")[1]}`);
    return `${what.startsWith("item:") ? `The row “${row?.title ?? "?"}”` : fieldName(what)} has a pen mark: correct the value, or confirm it`;
  }
  if (kind === NOTES_UNCHECKED) return "Look at the drawn notes and tick the box below";
  if (kind === "rule_failed") return `“${RULES[what] || what}” fails (tick it below, with a note)`;
  return b;
}
// Many unresolved discrepancies read better as one count than as a list of ids.
function blockerTexts(left) {
  const open = left.filter((b) => b.startsWith("discrepancy_unresolved:"));
  const rest = left.filter((b) => !b.startsWith("discrepancy_unresolved:")).map(blockerText);
  if (open.length) rest.unshift(`${open.length} open critical discrepanc${open.length === 1 ? "y" : "ies"} (fix, keep with a note, or resolve each one)`);
  return rest;
}
function updateReadiness() {
  const line = document.getElementById("readiness");
  const approve = document.getElementById("approve");
  if (!line || !approve) return;
  const { left, needsNote, ready } = readiness();
  approve.disabled = !ready;
  if (ready) line.replaceChildren(pill(["Ready to approve", "s-ok"]));
  else {
    const reasons = blockerTexts(left);
    if (needsNote) reasons.push("accepting a failed check needs a note");
    line.replaceChildren(pill(["Not ready", "s-warn"]), el("span", { class: "small" }, ` ${reasons.join(" · ")}`));
  }
}

function renderReview() {
  const card = document.getElementById("review-card");
  if (!data.review) { card.remove(); return; }
  const status = data.review_status;
  card.replaceChildren(el("div", { id: "review-message", class: "message", role: "status" }));
  if (!editable()) {
    const decision = [...events].reverse().find((e) => e.action === status.replace(/d$/, ""));
    card.append(el("div", { class: "decided" }, pill(DECIDED[status]),
      el("span", { class: "small" }, decision ? ` by ${decision.reviewer} · ${when(decision.at)}${decision.note ? ` · “${decision.note}”` : ""}` : " Its values are final.")));
    const { next } = neighbours();
    const after = next || queue?.find((e) => e.id !== ID);
    if (after) card.append(el("a", { class: "button primary next-doc", href: `/review/${after.id}` }, "Next document to review →"));
    return;
  }
  // Without accounts the reviewer types a name (kept in this browser); once known it takes one
  // line. With accounts the header already says who is signed in, and the server records it.
  if (SESSION.auth !== "accounts") {
    const name = stored("documind.reviewer");
    const field = el("label", { class: `reviewer${name ? " hidden" : ""}` }, el("span", { class: "muted small" }, "Your name"),
      el("input", { id: "reviewer", value: name, maxlength: "100", autocomplete: "name" }));
    if (name) {
      const change = el("button", { type: "button", class: "link" }, "Change");
      change.addEventListener("click", () => { known.remove(); field.classList.remove("hidden"); field.querySelector("input").focus(); });
      const known = el("p", { class: "muted small flush" }, "Reviewing as ", el("strong", {}, name), " · ", change);
      card.append(known);
    }
    card.append(field);
  }
  card.append(el("div", { id: "readiness", class: "readiness", role: "status" }));
  const failed = (data.review.checks || []).filter((c) => c.outcome === "fail" && c.rule !== "R-REQ-001");
  if (failed.length) {
    const box = el("details", { class: "overrides" }, el("summary", {}, `Accept ${failed.length === 1 ? "the failed check" : `failed checks (${failed.length})`} anyway…`));
    for (const c of failed) {
      const input = el("input", { type: "checkbox", value: c.rule });
      input.addEventListener("change", updateReadiness);
      box.append(el("label", {}, input, `${RULES[c.rule] || c.rule} (expected ${c.expected ?? "?"}, read ${c.observed ?? "?"})`));
    }
    card.append(box);
  }
  if ((data.review.blockers || []).includes(NOTES_UNCHECKED)) {
    const input = el("input", { type: "checkbox", value: NOTES_UNCHECKED });
    input.addEventListener("change", updateReadiness);
    card.append(el("div", { class: "overrides" }, el("label", {}, input, "I have looked at the notes drawn on the page")));
  }
  const note = el("textarea", { id: "decision-note", rows: "1", maxlength: "2000", placeholder: "Note: needed to reject, or to accept a failed check", "aria-label": "Decision note" });
  note.addEventListener("input", updateReadiness);
  const approve = el("button", { type: "button", class: "primary", id: "approve" }, "Approve");
  const reject = el("button", { type: "button", class: "danger hold", title: "Rejecting is final: hold the button to confirm" }, "Hold to reject");
  approve.addEventListener("click", () => decide("approve"));
  // Prevent the keyboard "click" a held Enter/Space would also send.
  reject.addEventListener("click", (e) => e.preventDefault());
  holdToConfirm(reject, () => decide("reject"));
  card.append(note, el("div", { class: "buttons" }, approve, reject));
  updateReadiness();
}

// A final action needs the button held down (mouse, touch, or Enter/Space) for HOLD_MS; letting
// go early cancels it. The fill is CSS (button.hold[data-holding]).
const HOLD_MS = 900;
function holdToConfirm(button, action) {
  let timer = 0;
  button.style.setProperty("--hold-ms", `${HOLD_MS}ms`);
  const start = () => {
    if (timer || button.disabled) return;
    button.dataset.holding = "";
    timer = setTimeout(() => { cancel(); action(); }, HOLD_MS);
  };
  const cancel = () => { clearTimeout(timer); timer = 0; delete button.dataset.holding; };
  button.addEventListener("pointerdown", start);
  for (const type of ["pointerup", "pointerleave", "pointercancel", "blur"]) button.addEventListener(type, cancel);
  button.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) { e.preventDefault(); start(); } });
  button.addEventListener("keyup", (e) => { if (e.key === "Enter" || e.key === " ") cancel(); });
}

async function loadEvents() {
  const response = await fetch(`/v1/extractions/${encodeURIComponent(ID)}/events`);
  events = response.ok ? (await response.json()).events : [];
}

let historyLoaded = false;
async function renderHistory() {
  if (!historyLoaded) {
    historyLoaded = true;
    await loadEvents();
    if (!editable()) renderReview();  // the "approved by …" line needs the trail
  } else {
    await loadEvents();
  }
  const box = document.getElementById("history");
  if (!box) return;
  if (!events.length) { box.replaceChildren(el("li", { class: "muted" }, "No review yet: nobody has checked or changed anything.")); return; }
  // Newest first: the last thing that happened is what a reviewer wants to see.
  box.replaceChildren(...[...events].reverse().map((e) => {
    const what = el("span", { class: "what" }, el("strong", {}, e.reviewer), ` ${ACTIONS[e.action] || e.action}`);
    if (e.action === "resolve_discrepancy") {
      const d = (discrepancies() || []).find((x) => x.id === e.field);
      what.append(` ${d ? d.message : e.field} as “${RESOLUTIONS[e.new_value] || e.new_value}”`);
    } else if (e.field) what.append(` ${eventTarget(e.field)}`);
    if (CHANGES.has(e.action)) what.append(": ", el("span", { class: "was" }, e.old_value ?? "—"), " → ", el("span", { class: "mono" }, e.new_value ?? "—"));
    // The machine's original reading, kept on every event (it never changes).
    if (e.machine_value != null && e.machine_value !== e.old_value) what.append(el("span", { class: "muted" }, ` (machine read ${e.machine_value})`));
    if (e.action === "approve" && e.new_value) what.append(` (accepted failed: ${e.new_value.split(",").map((r) => RULES[r] || r).join(", ")})`);
    if (e.note) what.append(el("span", { class: "muted" }, ` · “${e.note}”`));
    return el("li", { class: `event ev-${e.action}` }, el("span", { class: "when" }, when(e.at)), what,
      el("span", { class: "ver muted", title: "The document's version after this action" }, `v${e.version}`));
  }));
}

// The real region from the page image, enlarged, with the used words outlined. A wide region
// (a whole row across the page) is split at large gaps into pieces, each enlarged on its own:
// one crop of the full width would be too thin to read.
function crop(ent) {
  const boxes = [...ent.evidence.map((e) => ({ ...px(e.bbox), role: e.role })),
    ...marksOn(ent).map((m) => ({ ...px(m.bbox), role: "pen" }))];
  const holder = el("div", { class: "crops" });
  for (const group of clusters(boxes)) holder.append(cropPiece(group, ent.title));
  return holder;
}

function clusters(boxes) {
  // Group boxes into lines (by vertical overlap), then split each line where the gap between
  // words is wider than 2.5 text heights.
  const sorted = [...boxes].sort((a, b) => a.y - b.y || a.x - b.x);
  const lines = [];
  for (const b of sorted) {
    const line = lines.find((l) => Math.min(l.y1, b.y + b.h) - Math.max(l.y0, b.y) > 0.4 * b.h);
    if (line) { line.boxes.push(b); line.y0 = Math.min(line.y0, b.y); line.y1 = Math.max(line.y1, b.y + b.h); }
    else lines.push({ y0: b.y, y1: b.y + b.h, boxes: [b] });
  }
  const groups = [];
  for (const line of lines) {
    const row = line.boxes.sort((a, b) => a.x - b.x);
    let group = [row[0]];
    for (const b of row.slice(1)) {
      const prev = group[group.length - 1];
      if (b.x - (prev.x + prev.w) > 2.5 * Math.max(prev.h, b.h)) { groups.push(group); group = [b]; }
      else group.push(b);
    }
    groups.push(group);
  }
  return groups;
}

function cropPiece(boxes, title) {
  const x0 = Math.min(...boxes.map((b) => b.x)), y0 = Math.min(...boxes.map((b) => b.y));
  const x1 = Math.max(...boxes.map((b) => b.x + b.w)), y1 = Math.max(...boxes.map((b) => b.y + b.h));
  const h = Math.max(...boxes.map((b) => b.h));
  const m = Math.max(6, h * 0.6);
  const sx = Math.max(0, x0 - m), sy = Math.max(0, y0 - m);
  const sw = Math.min(img.naturalWidth - sx, x1 - x0 + 2 * m), sh = Math.min(img.naturalHeight - sy, y1 - y0 + 2 * m);
  // Text about 40 px tall on screen, but never wider than the panel.
  const scale = Math.min(40 / h, 420 / sw, 8);
  const dpr = window.devicePixelRatio || 1;
  const canvas = el("canvas", { role: "img", "aria-label": `Enlarged region of ${title}` });
  canvas.width = Math.round(sw * scale * dpr);
  canvas.height = Math.round(sh * scale * dpr);
  canvas.style.setProperty("--crop-w", `${Math.round(sw * scale)}px`);
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
  ctx.lineWidth = 2 * dpr;
  const f = scale * dpr;
  for (const b of boxes) {
    const dashed = b.role === "label" || b.role === "rate";
    ctx.strokeStyle = b.role === "pen" ? "#c2378f" : dashed ? "#888780" : b.role === "description" ? "#7f77dd" : "#378add";
    ctx.setLineDash(dashed ? [6 * dpr, 4 * dpr] : []);
    ctx.strokeRect((b.x - sx) * f - 2 * dpr, (b.y - sy) * f - 2 * dpr, b.w * f + 4 * dpr, b.h * f + 4 * dpr);
  }
  return canvas;
}

// ---------- toolbar, tabs and keyboard ----------
function wireToolbar() {
  document.querySelectorAll("button[data-layer]").forEach((button) => {
    button.addEventListener("click", () => {
      const on = button.getAttribute("aria-pressed") !== "true";
      button.setAttribute("aria-pressed", String(on));
      const layer = document.querySelector(`#overlay g[data-layer="${button.dataset.layer}"]`);
      if (layer) layer.classList.toggle("hidden", !on);
    });
  });
  document.querySelectorAll("[data-zoom]").forEach((button) => {
    button.addEventListener("click", () => setZoom(Number(button.dataset.zoom)));
  });
  // Ctrl + wheel over the page zooms the page, not the browser.
  document.getElementById("viewer").addEventListener("wheel", (event) => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    setZoom(event.deltaY < 0 ? 1 : -1);
  }, { passive: false });
}

// One column (< 1024 px): one section at a time. Two columns: the tabs are hidden and ignored.
function setTab(tab) {
  const review = document.getElementById("review");
  if (!review) return;
  review.dataset.tab = tab;
  for (const b of review.querySelectorAll(".tabs [data-tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === tab));
}
function wireTabs() {
  for (const b of document.querySelectorAll(".tabs [data-tab]")) b.addEventListener("click", () => setTab(b.dataset.tab));
}

function setZoom(step) {
  const next = step === 0 ? 2 : Math.max(0, Math.min(ZOOMS.length - 1, zoom + step));
  if (next === zoom && step !== 0) return;
  zoom = next;
  // CSSOM custom property, not a style attribute in the HTML: allowed by the production CSP.
  document.getElementById("stage").style.setProperty("--zoom", `${ZOOMS[zoom]}%`);
  document.getElementById("zoom-level").textContent = `${ZOOMS[zoom]}%`;
  document.querySelector('[data-zoom="-1"]').disabled = zoom === 0;
  document.querySelector('[data-zoom="1"]').disabled = zoom === ZOOMS.length - 1;
  if (pinned) scrollToEntity(pinned);
}

document.addEventListener("keydown", (event) => {
  if (!entities.length || event.ctrlKey || event.metaKey || event.altKey) return;
  // Keys typed into a form belong to the form (arrows move the caret, Esc stays).
  if (event.target.closest?.("input, textarea, select, [contenteditable]")) return;
  if (event.key === "Escape") { pin(null); return; }
  if (event.key === "[" || event.key === "]") {
    const link = document.getElementById(event.key === "[" ? "queue-prev" : "queue-next");
    if (link?.href) location.assign(link.href);
    return;
  }
  // Enter edits the selected field (also when focus is on its row, which a click leaves there).
  const onRow = event.target.closest?.(".rows [data-ent]");
  if (event.key === "Enter" && pinned && (onRow || !event.target.closest?.("button, a, summary"))) {
    const input = document.querySelector("#pop .value-input");
    if (input) { event.preventDefault(); input.focus(); input.select?.(); }
    return;
  }
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  event.preventDefault();
  const at = pinned ? order.indexOf(pinned) : -1;
  const next = event.key === "ArrowDown" ? Math.min(order.length - 1, at + 1) : Math.max(0, at - 1);
  pin(order[next], true);
});

load();
