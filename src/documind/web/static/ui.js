// Small helpers shared by the shell pages (Overview, Documents, Approvals, Audit log). The review
// page keeps its own copies (review.js). Every server value goes in as text, never as HTML.
"use strict";

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v; else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c ?? "")));
  return node;
}
function pill([text, cls]) { return el("span", { class: `pill ${cls}` }, text); }

// Where a document stands (reporting.review_state on the server), in words and colour.
const STATE_PILLS = {
  processing: ["Reading…", "s-none busy"],
  failed: ["Failed", "s-bad"],
  retake: ["Retake photo", "s-bad"],
  needs_review: ["Needs review", "s-warn"],
  in_review: ["In review", "s-warn"],
  approved: ["Approved", "s-ok"],
  rejected: ["Rejected", "s-bad"],
  accepted: ["Accepted by machine", "s-machine"],
};
const KIND_NAMES = { invoice: "Invoice", receipt: "Receipt", credit_note: "Credit note", delivery_note: "Delivery note" };

// Why the machine sent a document to a person (`reasons` in GET /v1/extractions), in a few words
// for a list. The review page has the full sentences (WORDS in review.js).
const REASON_FIELDS = {
  supplier_name: "Supplier", document_number: "Document number", date: "Date", due_date: "Due date", currency: "Currency",
  subtotal: "Subtotal", tax: "Tax", total: "Total", amount_paid: "Amount paid",
};
const REASON_WORDS = {
  pen_mark: "pen mark", uncertain_ocr: "uncertain reading", required_field_missing: "not found", value_unreadable: "unreadable",
  ocr_document_number_unchecked: "confirm it", field_conflict: "different values found", inferred_value: "computed, not printed",
  amount_format_uncertain: "decimal point unclear", llm_value_failed_arithmetic: "did not add up",
  line_items_pen_mark: "Pen mark on a line item", drawing_notes_on_page: "Notes drawn on the page",
  line_items_unverified: "Line items do not add up", line_items_absent: "No goods found",
  multiple_documents: "Several documents in one photo", document_cut_off: "Paper cut off in the photo",
  document_boundary_uncertain: "Unclear where the document ends", pages_not_read: "Some pages not read",
  marginal_resolution: "Small text in the photo", insufficient_resolution: "Text too small to read", too_blurry: "Photo too blurry",
  numbers_unreadable: "Numbers unreadable", unread_marks: "Some print not read",
};
function reasonText(code) {
  // "approval_check:…": the rules accepted it, but approving it would have been blocked (ADR-0075).
  const parts = code.replace(/^approval_check:/, "").split(":");
  if (parts[0] === "required_field_missing" && REASON_FIELDS[parts[1]]) return `${REASON_FIELDS[parts[1]]}: not found`;
  if (parts[0] === "rule_failed") return "A check failed";
  if (parts[0] === "discrepancy_unresolved") return "A discrepancy to resolve";
  const plain = (c) => REASON_WORDS[c] || c.replaceAll("_", " ");
  if (parts[0].startsWith("R-")) return "A check failed";
  if (REASON_FIELDS[parts[0]] && parts[1]) return `${REASON_FIELDS[parts[0]]}: ${parts[1].startsWith("failed") ? "a check failed" : plain(parts[1])}`;
  const text = plain(parts[0]);
  return text[0].toUpperCase() + text.slice(1);
}
// Pen marks first: they can mean that a person changed the amount. At most two, then a count.
function reasonLine(e) {
  if (e.state === "failed") return "The file could not be read";
  if (!["needs_review", "in_review", "retake"].includes(e.state)) return "";
  const drawn = (r) => /pen_mark|drawing_notes/.test(r);
  const reasons = [...new Set([...(e.reasons || [])].sort((a, b) => drawn(b) - drawn(a)).map(reasonText))];
  if (!reasons.length) return e.state === "in_review" ? "Not decided yet" : "";
  return reasons.slice(0, 2).join(" · ") + (reasons.length > 2 ? ` · ${reasons.length - 2} more` : "");
}
function plural(n, one, many = `${one}s`) { return `${n} ${n === 1 ? one : many}`; }

const RELATIVE = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
function ago(iso) {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  for (const [unit, size] of [["year", 31536000], ["month", 2592000], ["day", 86400], ["hour", 3600], ["minute", 60]]) {
    if (Math.abs(seconds) >= size) return RELATIVE.format(Math.round(seconds / size), unit);
  }
  return "just now";
}
function exact(iso) { return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }); }

// An amount as the server sent it (a decimal string), grouped for reading; never re-rounded.
function money(amount, currency) {
  if (amount == null) return "—";
  const [whole, cents] = String(amount).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${currency && currency !== "not stated" ? `${currency} ` : ""}${grouped}${cents != null ? `.${cents}` : ""}`;
}

async function getJSON(url) {
  await SESSION_READY;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status}`);
  return response.json();
}

// One line for "nothing here" / "could not load", in place of a list.
function emptyRow(colspan, text) { return el("tr", {}, el("td", { colspan, class: "muted empty" }, text)); }
function failed(box, what) {
  box.replaceChildren(el("p", { class: "message s-bad" }, `Could not load ${what}. Check the connection and reload the page.`));
}
