// Verification in the review workspace (PR #5 contract: verification-api-contract.md, and
// design-system/pages/document-review.md "Agreed with the verification backend"). Loaded before
// review.js; it uses review.js's helpers (el, pill, write, refresh…) only when called.
//
// Rules this file keeps (MASTER.md §6):
// - A candidate is a suggestion. It is never put into an input; using one is an explicit click on
//   a button that names the value. A vote is never called "verified".
// - OCR agreement, confidence and rule outcomes are shown as separate signals, never one score.
// - Keeping a doubted value needs a note (the server refuses it otherwise: 422 note_required).
"use strict";

const SEVERITY = { critical: ["Critical", "s-bad"], warning: ["Warning", "s-warn"], info: ["Info", "s-none"] };
const SOURCES = {
  reread_vote: "re-read vote", reread_reading: "re-read", reread_digits: "re-read digits",
  qty_x_unit_price: "quantity × unit price", sum: "item sum", arithmetic: "arithmetic",
  date_other_order: "other day/month order", reading: "first reading", decimal_inserted: "decimal point added",
};
const RESOLUTIONS = { value_is_correct: "The printed values are right", not_applicable: "Does not apply to this document" };
const ITEM_ATTRS = [["description", "Description"], ["quantity", "Quantity"], ["unit_price", "Unit price"], ["amount", "Amount"], ["tax_rate", "Tax rate %"]];
const ITEM_HINTS = { quantity: "2", unit_price: "1234.56", amount: "1234.56", tax_rate: "18" };

// ---------- reading the response ----------
function discrepancies() { return data.review?.discrepancies ?? null; }  // null: no result yet
function discrepanciesOn(kind, key) {
  return (discrepancies() || []).filter((d) => d.target.kind === kind &&
    (kind === "field" ? d.target.field === key : kind === "item" ? d.target.row === key : d.id === key));
}
function openOf(list, severity) { return list.filter((d) => d.status === "open" && (!severity || d.severity === severity)); }
// The worst open severity, as a machine state for the row pill: critical → Fix, warning → Check.
function discrepancyState(list) {
  if (openOf(list, "critical").length) return "bad";
  if (openOf(list, "warning").length) return "warn";
  return null;
}
function rowTitle(row) {
  const it = (data.review?.items || []).find((i) => i.row === row);
  return it ? `row “${it.description || row}”` : `row ${row}`;
}
// "line_items[m4].amount" → "row “Garden gloves”, amount"
function eventTarget(field) {
  const m = /^line_items\[(\w+)\](?:\.(\w+))?$/.exec(field || "");
  if (!m) return fieldName(field);
  const attr = ITEM_ATTRS.find(([k]) => k === m[2]);
  return `${rowTitle(m[1])}${attr ? `, ${attr[1].toLowerCase()}` : ""}`;
}

// ---------- writes ----------
async function send(method, path, body, done) {
  const reviewer = reviewerName();
  if (!reviewer || busy) return null;
  busy = true;
  const result = await write(method, `/v1/extractions/${encodeURIComponent(ID)}${path}`, { ...body, reviewer, expected_version: data.version });
  busy = false;
  if (!result.ok) { problem(result); return null; }
  data = result.json;
  refresh(done);
  return result.json;
}
function editItem(row, body, done) { return send("PATCH", `/items/${encodeURIComponent(row)}`, body, done); }
function resolveDiscrepancy(id, resolution, note) {
  return send("POST", `/discrepancies/${encodeURIComponent(id)}/resolve`, { resolution, note }, "Resolved.");
}

// ---------- the discrepancy block inside a field or row card ----------
function signalsLine(s) {
  const parts = [];
  if (typeof s.ocr_agreement === "number") parts.push(`OCR agreement ${s.ocr_agreement.toFixed(2)}`);
  if (s.read_by) parts.push(`read ${s.read_by}`);
  if (typeof s.confidence === "number") parts.push(`calibrated confidence ${confText(s.confidence)}`);
  for (const r of s.rules || []) parts.push(`${RULES[r.rule] || r.rule}: ${{ pass: "pass", fail: "fail", unable_to_evaluate: "not checked" }[r.outcome] || r.outcome}`);
  return parts.join(" · ");
}

// apply(value): what "Use this value" does for this target (a field or an item attribute).
function discrepancyBlock(d, apply, keep) {
  const box = el("section", { class: `disc disc-${d.severity}${d.status === "resolved" ? " resolved" : ""}`, "aria-label": `${SEVERITY[d.severity]?.[0] || d.severity} discrepancy` });
  box.append(el("div", { class: "disc-head" }, pill(SEVERITY[d.severity] || [d.severity, "s-none"]),
    el("strong", {}, d.message)));
  if (d.why_severity) box.append(el("p", { class: "muted small flush" }, d.why_severity));
  if (d.crop && img?.complete && img.naturalWidth) box.append(cropRegion(d.crop, d.message));
  const signals = signalsLine(d.signals || {});
  if (signals) box.append(el("p", { class: "muted small signals" }, signals));
  if (d.status === "resolved") {
    const r = d.resolution || {};
    box.append(el("p", { class: "small flush" }, pill(["Resolved", "s-ok"]),
      ` ${RESOLUTIONS[r.kind] || r.kind || ""}${r.by ? ` · ${r.by}` : ""}${r.at ? ` · ${when(r.at)}` : ""}${r.note ? ` · “${r.note}”` : ""}`));
    return box;
  }
  if (d.candidates?.length) {
    const list = el("ul", { class: "candidates" });
    for (const c of d.candidates) {
      const why = c.supports.map((s) => `${SOURCES[s.source] || s.source}: ${s.detail}`).join(" · ");
      const li = el("li", {}, el("span", { class: "cand-value mono" }, c.value), el("span", { class: "muted small cand-why" }, why));
      if (editable() && apply) {
        const use = el("button", { type: "button", class: "small-btn" }, `Use ${c.value}`);
        use.title = "A suggestion from the re-reads and checks: nothing is changed until you click";
        use.addEventListener("click", () => apply(c.value));
        li.append(use);
      }
      list.append(li);
    }
    box.append(el("p", { class: "small flush cand-title" }, "Suggestions (not applied):"), list);
  }
  if (d.sum_search) box.append(sumSearch(d.sum_search));
  if (editable() && keep) box.append(keep);
  return box;
}

function sumSearch(s) {
  const text = {
    unique: "Exactly one set of the suggested values makes the rows add up",
    ambiguous: "More than one set of values would make the rows add up",
    none: "No combination of the suggestions makes the rows add up",
    too_many: "Too many combinations to search",
    target_unconfirmed: "The subtotal itself is not confirmed, so the sum cannot be searched",
  }[s.outcome] || s.outcome;
  const p = el("p", { class: "small flush" }, `${text}${s.target ? ` (target ${s.target})` : ""}.`);
  if (s.assignment?.length) p.append(" ", el("span", { class: "muted" }, s.assignment.map((a) => `${rowTitle(a.row)} = ${a.value}`).join(" · ")));
  return p;
}

// "Keep this value" with the note the server requires while a critical is open.
function keepForm(label, onKeep) {
  const form = el("form", { class: "keep" });
  const note = el("input", { placeholder: "Why the printed value is right (required)", "aria-label": "Note for keeping the value", maxlength: "2000" });
  const button = el("button", { type: "submit" }, label);
  button.disabled = true;
  note.addEventListener("input", () => { button.disabled = !note.value.trim(); });
  form.addEventListener("submit", (e) => { e.preventDefault(); if (note.value.trim()) onKeep(note.value.trim()); });
  form.append(note, button);
  return form;
}

function resolveForm(d) {
  const form = el("form", { class: "keep" });
  const choice = el("select", { "aria-label": "Resolution" }, ...Object.entries(RESOLUTIONS).map(([k, t]) => el("option", { value: k }, t)));
  const note = el("input", { placeholder: "Why (required)", "aria-label": "Note for the resolution", maxlength: "2000" });
  const button = el("button", { type: "submit" }, "Resolve");
  button.disabled = true;
  note.addEventListener("input", () => { button.disabled = !note.value.trim(); });
  form.addEventListener("submit", (e) => { e.preventDefault(); if (note.value.trim()) resolveDiscrepancy(d.id, choice.value, note.value.trim()); });
  form.append(choice, note, button);
  return form;
}

// The real page region of a discrepancy (normalized crop on page.png), enlarged.
function cropRegion(r, title) {
  const W = img.naturalWidth, H = img.naturalHeight;
  const sx = Math.max(0, r.x0 * W), sy = Math.max(0, r.y0 * H);
  const sw = Math.min(W - sx, (r.x1 - r.x0) * W), sh = Math.min(H - sy, (r.y1 - r.y0) * H);
  const scale = Math.min(420 / sw, 120 / sh, 6);
  const dpr = window.devicePixelRatio || 1;
  const canvas = el("canvas", { role: "img", "aria-label": `Page region: ${title}`, class: "disc-crop" });
  canvas.width = Math.max(1, Math.round(sw * scale * dpr));
  canvas.height = Math.max(1, Math.round(sh * scale * dpr));
  canvas.style.setProperty("--crop-w", `${Math.round(sw * scale)}px`);
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
  return canvas;
}

// ---------- field cards ----------
function fieldDiscrepancies(ent) {
  const list = discrepanciesOn("field", ent.name);
  if (!list.length) return null;
  const holder = el("div", { class: "discs" });
  for (const d of list) {
    const apply = (value) => saveField(ent.name, { value, note: `Suggestion used: ${value}` });
    const keep = ent.field.value != null && ent.value === d.value
      ? keepForm(`Keep ${d.value ?? "the value"}`, (note) => saveField(ent.name, { confirm: true, note })) : null;
    holder.append(discrepancyBlock(d, apply, keep));
  }
  return holder;
}

// ---------- item cards ----------
function itemCard(ent) {
  const it = ent.item;
  const out = [];
  const facts = [];
  if (it.origin === "added") facts.push("Added by a reviewer: not printed on the page");
  if (it.removed) facts.push(`Removed${it.removal?.by ? ` by ${it.removal.by}` : ""}${it.removal?.note ? ` · “${it.removal.note}”` : ""}`);
  if (it.computed?.length) facts.push(`Computed, not printed: ${it.computed.join(", ")}`);
  const changed = ITEM_ATTRS.filter(([k]) => it.machine && it[k] !== it.machine[k]);
  for (const [k, label] of changed) facts.push(`${label}: the machine read ${it.machine[k] ?? "nothing"}`);
  for (const [k, r] of Object.entries(it.reviewed || {})) {
    facts.push(`${ITEM_ATTRS.find(([a]) => a === k)?.[1] || k} ${REVIEWED[r.state] || r.state} by ${r.by}${r.note ? ` · “${r.note}”` : ""}`);
  }
  if (facts.length) out.push(el("ul", {}, ...facts.map((f) => el("li", {}, f))));
  const holder = el("div", { class: "discs" });
  for (const d of discrepanciesOn("item", it.row)) {
    const attr = d.target.attribute;
    const apply = attr ? (value) => editItem(it.row, { [attr]: value, note: `Suggestion used: ${value}` }, `${ent.title}: ${attr} saved.`) : null;
    const keep = attr && it[attr] != null && String(it[attr]) === String(d.value)
      ? keepForm(`Keep ${d.value}`, (note) => editItem(it.row, { confirm: [attr], note }, `${ent.title}: kept.`)) : null;
    holder.append(discrepancyBlock(d, apply, keep));
  }
  if (holder.children.length) out.push(holder);
  if (editable()) out.push(itemEditForm(ent));
  return out;
}

function itemInputs(values) {
  const inputs = {};
  const grid = el("div", { class: "item-grid" });
  for (const [k, label] of ITEM_ATTRS) {
    inputs[k] = el("input", { value: values?.[k] ?? "", autocomplete: "off", spellcheck: "false", placeholder: ITEM_HINTS[k] || "", "aria-label": label, class: k === "description" ? "" : "mono" });
    grid.append(el("label", { class: k === "description" ? "wide" : "" }, el("span", { class: "muted small" }, label), inputs[k]));
  }
  return { grid, inputs };
}

function itemEditForm(ent) {
  const it = ent.item;
  const form = el("form", { class: "edit" });
  if (it.removed) {
    const restore = el("button", { type: "button" }, "Restore row");
    restore.addEventListener("click", () => editItem(it.row, { removed: false }, `${ent.title}: restored.`));
    form.append(el("div", { class: "buttons" }, restore));
    return form;
  }
  const { grid, inputs } = itemInputs(it);
  const note = el("input", { placeholder: "Note (optional; required to remove)", "aria-label": "Note", maxlength: "2000" });
  const save = el("button", { type: "submit", class: "primary" }, "Save row");
  const confirm = el("button", { type: "button" }, "Machine values are right");
  const remove = el("button", { type: "button", class: "danger" }, "Remove row");
  const hasCritical = openOf(discrepanciesOn("item", it.row), "critical").length > 0;
  if (it.origin === "added") confirm.disabled = true;
  confirm.title = hasCritical ? "A critical discrepancy is open: keep a value from its card, with a note" : "";
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    // Only what changed goes to the server; an emptied input clears the value (null).
    const body = {};
    for (const [k] of ITEM_ATTRS) {
      const v = inputs[k].value.trim();
      if (v !== String(it[k] ?? "")) body[k] = v === "" ? null : v;
    }
    if (!Object.keys(body).length) { message("Nothing changed in this row.", "s-warn"); return; }
    if (note.value.trim()) body.note = note.value.trim();
    editItem(it.row, body, `${ent.title}: saved.`);
  });
  confirm.addEventListener("click", () => editItem(it.row, { confirm: true, ...(note.value.trim() ? { note: note.value.trim() } : {}) }, `${ent.title}: checked.`));
  remove.addEventListener("click", () => {
    if (!note.value.trim()) { message("Write why in the note first: removing a row needs a reason.", "s-warn"); note.focus(); return; }
    editItem(it.row, { removed: true, note: note.value.trim() }, `${ent.title}: removed.`);
  });
  form.append(grid, note, el("div", { class: "buttons" }, confirm, save, remove));
  return form;
}

// "Add a row" under the line items: inserted after the selected row, or first.
function addRowControl() {
  if (!editable() || !data.review?.items) return null;
  const wrap = el("div", { class: "add-row" });
  const open = el("button", { type: "button" }, "+ Add a row the machine missed");
  open.addEventListener("click", () => {
    const { grid, inputs } = itemInputs({});
    const note = el("input", { placeholder: "Note (optional)", "aria-label": "Note", maxlength: "2000" });
    const save = el("button", { type: "submit", class: "primary" }, "Add row");
    const cancel = el("button", { type: "button" }, "Cancel");
    const form = el("form", { class: "edit" }, grid, note, el("div", { class: "buttons" }, save, cancel));
    cancel.addEventListener("click", () => wrap.replaceChildren(open));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!inputs.description.value.trim()) { message("A new row needs a description.", "s-warn"); inputs.description.focus(); return; }
      const after = pinned?.startsWith("i:") ? pinned.slice(2) : null;
      const body = { after, description: inputs.description.value.trim() };
      for (const [k] of ITEM_ATTRS.slice(1)) if (inputs[k].value.trim()) body[k] = inputs[k].value.trim();
      if (note.value.trim()) body.note = note.value.trim();
      const result = await send("POST", "/items", body, "Row added.");
      if (result?.added_row) pin(`i:${result.added_row}`, true);
    });
    wrap.replaceChildren(form);
    inputs.description.focus();
  });
  wrap.append(open);
  return wrap;
}

// ---------- the document-level card (e.g. the items do not add up) ----------
function documentCard(ent) {
  const d = ent.discrepancy;
  return [discrepancyBlock(d, null, d.status === "open" && editable() ? resolveForm(d) : null)];
}
