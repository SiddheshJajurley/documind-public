// Audit log (design-system/pages/document-list.md, "Audit log"): GET /v1/events, read-only.
"use strict";

const PAGE = 50;
const ACTION_NAMES = {
  confirm_field: "Checked a field", correct_field: "Corrected a field", approve: "Approved", reject: "Rejected",
  confirm_item: "Checked a row", correct_item: "Corrected a row", add_item: "Added a row", remove_item: "Removed a row",
  restore_item: "Restored a row", resolve_discrepancy: "Resolved a discrepancy", delete: "Deleted the document",
};
const FIELD_NAMES = {
  supplier_name: "Supplier", document_number: "Document number", date: "Date", due_date: "Due date", currency: "Currency",
  subtotal: "Subtotal", tax: "Tax", total: "Total", amount_paid: "Amount paid",
};
const view = { reviewer: "", action: "", offset: 0 };

function target(e) {
  if (!e.field) return "";
  const row = /^line_items\[(\w+)\](?:\.(\w+))?$/.exec(e.field);
  if (row) return `row ${row[1]}${row[2] ? ` · ${row[2].replace("_", " ")}` : ""}`;
  if (e.action === "resolve_discrepancy") return e.field.split(":").slice(-1)[0].replaceAll("_", " ");
  return FIELD_NAMES[e.field] || e.field;
}

function change(e) {
  const out = el("span", {});
  const what = target(e);
  if (what) out.append(el("span", { class: "muted" }, `${what}: `));
  if (e.action.startsWith("correct")) out.append(el("span", { class: "was" }, e.old_value ?? "—"), " → ", el("span", { class: "mono" }, e.new_value ?? "—"));
  else if (e.action === "resolve_discrepancy") out.append(e.new_value === "value_is_correct" ? "the printed value is right" : "does not apply");
  else if (e.action === "approve" && e.new_value) out.append(`accepted failed rules: ${e.new_value}`);
  else if (e.new_value) out.append(el("span", { class: "mono" }, e.new_value));
  // The machine's original reading, kept on every event.
  if (e.machine_value != null && e.machine_value !== e.old_value) out.append(el("span", { class: "muted small" }, ` (machine read ${e.machine_value})`));
  return out.childNodes.length ? out : "";
}

async function refresh() {
  const p = new URLSearchParams({ limit: String(PAGE), offset: String(view.offset) });
  if (view.reviewer) p.set("reviewer", view.reviewer);
  if (view.action) p.set("action", view.action);
  let body;
  try { body = await getJSON(`/v1/events?${p}`); } catch {
    document.getElementById("rows").replaceChildren(emptyRow(6, "Could not load the audit log. Check the connection and reload the page."));
    return;
  }
  const people = document.getElementById("reviewer");
  if (people.options.length === 1) for (const r of body.reviewers) people.append(el("option", { value: r }, r));
  const rows = document.getElementById("rows");
  rows.replaceChildren(...(body.events.length ? body.events.map((e) => el("tr", {},
    el("td", { class: "mono small", title: exact(e.at) }, exact(e.at)),
    el("td", { "data-label": "Who" }, e.reviewer),
    el("td", { "data-label": "Action" }, ACTION_NAMES[e.action] || e.action),
    el("td", { "data-label": "Document" }, e.extraction_id ? el("a", { href: `/review/${e.extraction_id}` }, e.original_name || "(no name)") : el("span", { class: "muted" }, "deleted")),
    el("td", { "data-label": "Change" }, change(e)),
    el("td", { "data-label": "Note", class: "note-cell" }, e.note ? `“${e.note}”` : ""))) : [emptyRow(6, "No review actions match.")]));
  document.getElementById("range").textContent = body.total ? `${body.offset + 1}–${body.offset + body.events.length} of ${body.total}` : "";
  document.getElementById("prev").disabled = body.offset === 0;
  document.getElementById("next").disabled = body.offset + body.events.length >= body.total;
}

const actions = document.getElementById("action");
for (const [k, label] of Object.entries(ACTION_NAMES)) actions.append(el("option", { value: k }, label));
for (const id of ["reviewer", "action"]) {
  document.getElementById(id).addEventListener("change", (e) => { view[id] = e.target.value; view.offset = 0; refresh(); });
}
document.getElementById("prev").addEventListener("click", () => { view.offset = Math.max(0, view.offset - PAGE); refresh(); });
document.getElementById("next").addEventListener("click", () => { view.offset += PAGE; refresh(); });
refresh();
