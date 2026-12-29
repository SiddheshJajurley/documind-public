// Documents and Approvals (design-system/pages/document-list.md): upload, then every document's
// latest reading with the server's filters, search and pages (GET /v1/extractions?latest=true).
// /approvals is the same list, fixed to the documents waiting for review. Every value from the
// server is inserted as text, never as HTML.
"use strict";

const PAGE = 50;
const APPROVALS = location.pathname === "/approvals";
const KINDS = { invoice: "Invoices", receipt: "Receipts", credit_note: "Credit notes", delivery_note: "Delivery notes", other: "Other documents" };
// The filter buttons: which reporting.review_state values each one keeps.
const FILTERS = [
  ["", "All"], ["needs_review,in_review", "Needs review"], ["approved", "Approved"],
  ["accepted", "Accepted by machine"], ["retake,failed", "Problems"], ["rejected", "Rejected"],
];

const params = new URLSearchParams(location.search);
const view = {
  kind: KINDS[params.get("kind")] ? params.get("kind") : "",
  state: APPROVALS ? "needs_review,in_review" : (params.get("state") || ""),
  q: params.get("q") || "",
  offset: Math.max(0, Number(params.get("offset")) || 0),
};

function syncUrl() {
  const p = new URLSearchParams();
  if (view.kind) p.set("kind", view.kind);
  if (view.state && !APPROVALS) p.set("state", view.state);
  if (view.q) p.set("q", view.q);
  if (view.offset) p.set("offset", String(view.offset));
  history.replaceState(null, "", `${location.pathname}${p.size ? `?${p}` : ""}`);
}

function setupHeader() {
  const title = APPROVALS ? "Approvals" : view.kind ? KINDS[view.kind] : "Documents";
  document.getElementById("page-title").textContent = title;
  document.title = `${title} · DocuMind`;
  if (APPROVALS) {
    document.getElementById("page-intro").textContent = "Documents the machine sent to a person, and documents a reviewer has started. Open one to check its values, then approve or reject it. Approval is not payment.";
    document.getElementById("upload-panel").remove();
    document.getElementById("filters").remove();
  } else {
    const box = document.getElementById("filters");
    for (const [state, label] of FILTERS) {
      const b = el("button", { type: "button", "aria-pressed": String(view.state === state) }, label);
      b.addEventListener("click", () => {
        view.state = state;
        view.offset = 0;
        for (const x of box.children) x.setAttribute("aria-pressed", String(x === b));
        refresh();
      });
      box.append(b);
    }
  }
  document.querySelector(".global-search").remove();  // this page's own search box does the same
  const search = document.getElementById("search");
  search.value = view.q;
  let timer = 0;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { view.q = search.value.trim(); view.offset = 0; refresh(); }, 250); });
  document.getElementById("search-form").addEventListener("submit", (e) => { e.preventDefault(); view.q = search.value.trim(); view.offset = 0; refresh(); });
  document.getElementById("prev").addEventListener("click", () => { view.offset = Math.max(0, view.offset - PAGE); refresh(); });
  document.getElementById("next").addEventListener("click", () => { view.offset += PAGE; refresh(); });
}

let seen = null;  // ids already listed, so rows that appear later can be highlighted
let loading = 0;
async function refresh() {
  syncUrl();
  const call = ++loading;
  const p = new URLSearchParams({ latest: "true", limit: String(PAGE), offset: String(view.offset) });
  if (view.kind) p.set("kind", view.kind);
  if (view.state) p.set("state", view.state);
  if (view.q) p.set("q", view.q);
  let body;
  try {
    body = await getJSON(`/v1/extractions?${p}`);
  } catch {
    document.getElementById("rows").replaceChildren(emptyRow(8, "Could not load the documents. Check the connection and reload the page."));
    return;
  }
  if (call !== loading) return;  // a newer request is on its way
  renderRows(body);
  if (!liveOk && body.extractions.some((e) => e.state === "processing")) {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(refresh, 2000);
  }
}

function renderRows({ extractions, total, offset }) {
  const rows = document.getElementById("rows");
  if (!extractions.length) {
    const filtered = view.state || view.kind || view.q;
    rows.replaceChildren(emptyRow(8, APPROVALS ? (view.q ? "No waiting document matches." : "All done: nothing is waiting for review.") : filtered ? "No documents match." : "Nothing yet: upload a file above."));
    if (!filtered && !APPROVALS) document.getElementById("upload-panel").open = true;
  } else {
    rows.replaceChildren(...extractions.map((e) => {
      const href = `/review/${e.id}`;
      const link = el("a", { href }, e.original_name || "(no name)");
      // Several documents in one file (Stage 6.1): say which one, and on which pages.
      if (e.parts > 1) link.append(` · ${e.part + 1} of ${e.parts}`);
      if (e.page_to && e.page_to > 1) link.append(` · pages ${e.page_from}–${e.page_to}`);
      const s = e.summary || {};
      const row = el("tr", { "data-href": href },
        el("td", { class: "file" }, link, s.document_number ? el("span", { class: "muted small sub" }, s.document_number) : ""),
        el("td", { "data-label": "Type" }, KIND_NAMES[e.kind] || el("span", { class: "muted" }, "—")),
        el("td", { "data-label": "Supplier" }, s.supplier_name || el("span", { class: "muted" }, "—")),
        el("td", { "data-label": "Date", class: "mono nowrap" }, s.date || ""),
        el("td", { "data-label": "Total", class: "num mono" }, money(s.total, s.currency)),
        el("td", { "data-label": "State" }, pill(STATE_PILLS[e.state] || [e.state, "s-none"])),
        el("td", { "data-label": "Why", class: "why" }, reasonLine(e)),
        el("td", { "data-label": "Added", class: "muted nowrap", title: exact(e.created_at) }, ago(e.created_at)));
      if (seen && !seen.has(e.id)) row.classList.add("fresh");
      return row;
    }));
  }
  seen = new Set(extractions.map((e) => e.id));
  document.getElementById("range").textContent = total
    ? `${offset + 1}–${offset + extractions.length} of ${total}${view.q ? ` matching “${view.q}”` : ""}` : "";
  document.getElementById("prev").disabled = offset === 0;
  document.getElementById("next").disabled = offset + extractions.length >= total;
  for (const e of extractions) batchChanged(e);  // also moves batch files along without the stream
}

// ---------- live list: the server pushes a "change" event per extraction change ----------
let liveOk = false, pollTimer = 0, refreshTimer = 0;
function setLive(state) {
  const badge = document.getElementById("live");
  badge.dataset.state = state;
  badge.lastChild.textContent = { live: "Live", connecting: "Connecting…", off: "Updates every 2 s" }[state];
}
function refreshSoon() {
  // Several changes in a row (one per part of a batch PDF, one per file) reload the list once.
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 250);
}
async function connectLive() {
  await SESSION_READY;
  if (!window.EventSource) { setLive("off"); return; }
  const source = new EventSource("/v1/extractions/stream");
  setLive("connecting");
  source.addEventListener("open", () => {
    const missed = !liveOk;  // first open, or back after a drop: changes may have been missed
    liveOk = true;
    setLive("live");
    if (missed) refreshSoon();
  });
  source.addEventListener("change", (event) => {
    batchChanged(JSON.parse(event.data));
    refreshSoon();
  });
  source.addEventListener("error", () => {
    liveOk = false;
    // The browser retries by itself; while it does, fall back to asking every 2 s.
    setLive(source.readyState === EventSource.CLOSED ? "off" : "connecting");
    refresh();
  });
}

// ---------- upload: one file goes to its review page; several stay here, in a batch ----------
async function upload(file) {
  const drop = document.getElementById("drop");
  if (drop.classList.contains("busy")) return;
  const msg = document.getElementById("upload-msg");
  msg.textContent = `Uploading ${file.name}…`;
  document.getElementById("upload-loader")?.remove();
  // Traces the logo while the upload runs; fills it in, then moves on to the review page.
  const loader = el("logo-trace-loader", { id: "upload-loader", loading: "", size: 56, "aria-label": "Uploading" });
  msg.before(loader);
  drop.classList.add("busy");
  const fail = (text) => {
    loader.remove();
    drop.classList.remove("busy");
    msg.textContent = text;
  };
  const form = new FormData();
  form.append("file", file);
  let response, body;
  try {
    response = await fetch("/v1/documents", { method: "POST", body: form });
    body = await response.json();
  } catch {
    fail("Upload failed. Check the connection and try again.");
    return;
  }
  if (!response.ok) {
    fail(`${body.title || "Upload failed"}. ${body.detail || ""}`);
    return;
  }
  loader.addEventListener("done", () => { window.location.href = `/review/${body.id}`; });
  loader.setAttribute("complete", "");
}

const MAX_FILES = 25;
const PARALLEL = 3;  // uploads at the same time
const BATCH_TEXT = {
  queued: "Queued", running: "Reading…", succeeded: "Read", rejected: "Rejected", failed: "Failed", deleted: "Deleted",
};
const batch = [];  // { file, row, id, state }
let running = 0;

function handleFiles(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  if (files.length === 1 && !batch.length) { upload(files[0]); return; }
  const msg = document.getElementById("upload-msg");
  if (files.length > MAX_FILES) msg.textContent = `Only the first ${MAX_FILES} files were taken.`;
  for (const file of files.slice(0, MAX_FILES)) addToBatch(file);
  pump();
}

function sizeText(bytes) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function addToBatch(file) {
  const box = document.getElementById("batch");
  box.classList.remove("hidden");
  const loader = el("logo-trace-loader", { loading: "", size: 22, "stroke-width": 3, "aria-label": `Uploading ${file.name}` });
  const bar = el("span", { class: "bi-bar" }, el("span", { class: "bi-fill" }));
  const state = el("span", { class: "bi-state" }, "Waiting");
  const name = el("span", { class: "bi-name" }, file.name);
  const row = el("li", { class: "batch-item", "data-state": "waiting" },
    loader, el("span", { class: "bi-main" }, el("span", { class: "bi-line" }, name, el("span", { class: "muted bi-size" }, sizeText(file.size))), bar), state);
  document.getElementById("batch-list").append(row);
  batch.push({ file, row, id: null, state: "waiting" });
  batchSummary();
}

function pump() {
  while (running < PARALLEL) {
    const next = batch.find((b) => b.state === "waiting");
    if (!next) return;
    running += 1;
    sendFile(next).finally(() => { running -= 1; pump(); });
  }
}

// XMLHttpRequest, not fetch: only XHR reports upload progress.
function sendFile(item) {
  setBatchState(item, "uploading");
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/v1/documents");
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", (e) => {
      if (!e.lengthComputable) return;
      const p = e.loaded / e.total;
      item.row.style.setProperty("--p", p.toFixed(3));
      item.row.querySelector(".bi-state").textContent = `${Math.round(p * 100)}%`;
    });
    xhr.addEventListener("load", () => {
      const body = xhr.response || {};
      if (xhr.status === 202) {
        item.id = body.id;
        item.row.style.setProperty("--p", "1");
        setBatchState(item, body.status, body.deduplicated ? "Already uploaded · " : "");
      } else {
        setBatchState(item, "error", body.title || `Upload failed (${xhr.status})`);
      }
      resolve();
    });
    xhr.addEventListener("error", () => { setBatchState(item, "error", "Upload failed: no connection"); resolve(); });
    const form = new FormData();
    form.append("file", item.file);
    xhr.send(form);
  });
}

function setBatchState(item, state, note = "") {
  if (item.state === state && !note) return;
  item.state = state;
  const { row } = item;
  row.dataset.state = state;
  const label = row.querySelector(".bi-state");
  const loader = row.querySelector("logo-trace-loader");
  if (state === "error") {
    label.textContent = note;
    loader?.remove();
  } else if (state === "succeeded") {
    label.replaceChildren(note, el("a", { href: `/review/${item.id}` }, "Open →"));
    loader?.setAttribute("complete", "");
  } else if (state === "rejected" || state === "failed" || state === "deleted") {
    label.replaceChildren(note, el("a", { href: `/review/${item.id}` }, BATCH_TEXT[state]));
    loader?.remove();
  } else if (state !== "uploading") {
    label.textContent = note + (BATCH_TEXT[state] || state);
  }
  batchSummary();
}

// From the live stream (one change) or a list reload (every row): move each file along.
function batchChanged(change) {
  const item = batch.find((b) => b.id === change.id);
  if (item) setBatchState(item, change.op === "delete" ? "deleted" : change.status);
}

function batchSummary() {
  const done = batch.filter((b) => ["succeeded", "rejected", "failed", "deleted", "error"].includes(b.state)).length;
  document.getElementById("batch-title").textContent = done === batch.length
    ? `${batch.length} files · all done` : `${batch.length} files · ${done} done`;
  document.getElementById("batch-clear").disabled = done !== batch.length;
}

function wireUpload() {
  const drop = document.getElementById("drop");
  if (!drop) return;  // Approvals: no upload
  document.getElementById("batch-clear").addEventListener("click", () => {
    batch.length = 0;
    document.getElementById("batch-list").replaceChildren();
    document.getElementById("batch").classList.add("hidden");
  });
  const dropCard = drop.querySelector(".drop-card");
  const input = document.getElementById("file");
  // Magnetic pull: the card leans a little toward the dragged file (CSS custom properties only,
  // which the CSP allows).
  const MAX_PULL = 18;
  const pull = (e) => {
    const r = drop.getBoundingClientRect();
    const dx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2);
    const dy = (e.clientY - (r.top + r.height / 2)) / (r.height / 2);
    dropCard.style.setProperty("--pull-x", `${(Math.max(-1, Math.min(1, dx)) * MAX_PULL).toFixed(1)}px`);
    dropCard.style.setProperty("--pull-y", `${(Math.max(-1, Math.min(1, dy)) * MAX_PULL * 0.6).toFixed(1)}px`);
  };
  const release = () => {
    drop.classList.remove("over");
    dropCard.style.removeProperty("--pull-x");
    dropCard.style.removeProperty("--pull-y");
  };
  drop.addEventListener("dragenter", (e) => {
    // While dragging, only the type is known, not the name.
    const type = e.dataTransfer.items[0]?.type || "";
    drop.querySelector(".drop-chip .tag").textContent = type === "application/pdf" ? "PDF" : type.startsWith("image/") ? "IMG" : "?";
    const n = e.dataTransfer.items.length;
    document.getElementById("drop-chip-name").textContent = n > 1 ? `${n} files` : "1 file";
  });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); pull(e); });
  drop.addEventListener("dragleave", (e) => { if (!drop.contains(e.relatedTarget)) release(); });
  drop.addEventListener("drop", (e) => { e.preventDefault(); release(); handleFiles(e.dataTransfer.files); });
  // The whole box opens the file picker (the label inside already does, on its own).
  drop.addEventListener("click", (e) => {
    if (!e.target.closest("label, input, a") && !drop.classList.contains("busy")) input.click();
  });
  drop.addEventListener("keydown", (e) => {
    if (e.target === drop && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); input.click(); }
  });
  input.addEventListener("change", () => {
    handleFiles(input.files);
    input.value = "";  // choosing the same file again still fires "change"
  });
  // Files dropped anywhere on the page open the panel and upload.
  document.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) document.getElementById("upload-panel").open = true; });
}

// A whole row opens the document (the link inside does too, and keeps Ctrl+click).
document.getElementById("rows").addEventListener("click", (e) => {
  const row = e.target.closest("tr[data-href]");
  if (!row || e.target.closest("a")) return;
  if (e.ctrlKey || e.metaKey) window.open(row.dataset.href, "_blank");
  else window.location.href = row.dataset.href;
});

setupHeader();
wireUpload();
refresh();
connectLive();
