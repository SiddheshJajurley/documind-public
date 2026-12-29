// Overview (design-system/pages/dashboard.md): real figures only, from GET /v1/overview and the
// list and events endpoints. Nothing here is called paid, payable or outstanding.
"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}

function hours(h) {
  if (h == null) return "—";
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} min`;
  return h < 48 ? `${h.toFixed(1)} h` : `${(h / 24).toFixed(1)} days`;
}

function metric(label, value, detail, href) {
  const body = [el("span", { class: "metric-label" }, label), el("span", { class: "metric-value" }, value), el("span", { class: "metric-detail muted" }, detail)];
  return href ? el("a", { class: "metric card", href }, ...body) : el("div", { class: "metric card" }, ...body);
}

function renderMetrics(o) {
  const s = (k) => o.states[k] || 0;
  const t = o.turnaround;
  document.getElementById("metrics").replaceChildren(
    metric("Waiting for review", String(s("needs_review") + s("in_review")), `${s("in_review")} already started`, "/approvals"),
    metric("Approved", String(s("approved")), `by a person · ${s("rejected")} rejected`, "/documents?state=approved"),
    metric("Accepted by machine", String(s("accepted")), "not reviewed by a person", "/documents?state=accepted"),
    metric("Problems", String(s("failed") + s("retake")), `${plural(s("retake"), "unreadable photo")} · ${plural(s("failed"), "failed file")}`, "/documents?state=retake,failed"),
    metric("Review turnaround", hours(t.median_hours), t.decided ? `median, read → decision · ${t.decided} decided` : "no document decided yet"),
    metric("Documents", String(o.documents), s("processing") ? `${s("processing")} being read now` : o.parts > o.documents ? `${o.parts} counted: some files hold several` : "none being read now", "/documents"),
  );
  document.getElementById("metrics").removeAttribute("aria-busy");
  document.getElementById("as-of").textContent = `As of ${new Date(o.as_of).toLocaleDateString(undefined, { dateStyle: "long" })}. Every figure is over the latest reading of each document, with reviewers' corrections applied.`;
}

// Money: one row per currency, one column per review state. Never summed across currencies.
const MONEY_COLUMNS = [
  ["approved", "Approved"], ["review", "Awaiting review"], ["accepted", "Accepted by machine"], ["retake", "Unreadable photo"],
];
function column(state) { return ["needs_review", "in_review"].includes(state) ? "review" : state; }
function moneyTable(rows, withKind) {
  const groups = new Map();
  for (const m of rows) {
    const col = column(m.state);
    if (!MONEY_COLUMNS.some(([c]) => c === col)) continue;
    const key = `${withKind ? m.kind : ""}|${m.currency}`;
    const g = groups.get(key) || { kind: m.kind, currency: m.currency, cells: {} };
    const cell = g.cells[col] || { cents: 0n, count: 0, missing: 0 };
    // Exact decimal arithmetic on cents (two decimals from the server), never floats.
    const [w, c = "0"] = m.sum.split(".");
    cell.cents += BigInt(w) * 100n + BigInt(c.padEnd(2, "0").slice(0, 2)) * (w.startsWith("-") ? -1n : 1n);
    cell.count += m.count;
    cell.missing += m.missing_total;
    g.cells[col] = cell;
    groups.set(key, g);
  }
  if (!groups.size) return el("p", { class: "muted" }, "No documents of this kind yet.");
  // The unreadable-photo column appears only when there is such a document.
  const columns = MONEY_COLUMNS.filter(([c]) => c !== "retake" || [...groups.values()].some((g) => g.cells.retake));
  const head = el("tr", {}, ...(withKind ? [el("th", {}, "Kind")] : []), el("th", {}, "Currency"), ...columns.map(([, t]) => el("th", { class: "num" }, t)));
  const body = [...groups.values()].sort((a, b) => (a.kind || "").localeCompare(b.kind || "") || a.currency.localeCompare(b.currency)).map((g) => el("tr", {},
    ...(withKind ? [el("td", {}, KIND_NAMES[g.kind] || "Unknown kind")] : []),
    el("td", {}, g.currency === "not stated" ? el("span", { class: "muted" }, "Not stated") : g.currency),
    ...columns.map(([c]) => {
      const cell = g.cells[c];
      if (!cell) return el("td", { class: "num muted" }, "—");
      // No document in the group has a readable total: there is no sum to show, not 0.00.
      if (cell.missing === cell.count) {
        return el("td", { class: "num muted" }, el("span", {}, "no total"),
          el("span", { class: "small cell-note" }, `${cell.count} doc${cell.count === 1 ? "" : "s"}`));
      }
      const abs = cell.cents < 0n ? -cell.cents : cell.cents;
      const text = `${cell.cents < 0n ? "-" : ""}${abs / 100n}.${String(abs % 100n).padStart(2, "0")}`;
      return el("td", { class: `num${c === "retake" ? " unreliable" : ""}`, title: c === "retake" ? "Read from photos too poor to trust" : "" },
        el("span", { class: "mono" }, money(text, null)),
        el("span", { class: "muted small cell-note" }, `${cell.count} doc${cell.count === 1 ? "" : "s"}${cell.missing ? ` · ${cell.missing} without a total` : ""}`));
    })));
  return el("table", { class: "list money" }, el("thead", {}, head), el("tbody", {}, ...body));
}

// Documents uploaded per day: one series (single hue, no legend: the title names it), thin
// bars with rounded tops, a recessive grid, a tooltip per day, and the same data as a table.
function renderDaily(days) {
  const box = document.getElementById("daily");
  const W = 600, H = 170, L = 30, B = 22, T = 8;
  const max = Math.max(1, ...days.map((d) => d.added));
  // A "nice" step (1, 2 or 5 × 10^n) giving at most 4 gridlines above zero.
  const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw || 1));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw));
  const top = Math.ceil(max / step) * step;
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const bw = (W - L) / days.length;
  const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "bars", role: "img", "aria-label": `Documents uploaded per day, last ${days.length} days; total ${days.reduce((a, d) => a + d.added, 0)}` });
  for (let v = 0; v <= top; v += step) {
    chart.append(svg("line", { x1: L, x2: W, y1: y(v), y2: y(v), class: v ? "grid" : "axis" }));
    const label = svg("text", { x: L - 6, y: y(v) + 4, class: "tick", "text-anchor": "end" });
    label.textContent = String(v);
    chart.append(label);
  }
  const tip = el("div", { class: "chart-tip hidden", role: "status" });
  days.forEach((d, k) => {
    const x = L + k * bw;
    if (d.added) {
      const h = Math.max(1, y(0) - y(d.added)), r = Math.min(4, (bw - 2) / 2, h);
      // Rounded top, square base (anchored to the baseline).
      chart.append(svg("path", { class: "bar", d: `M${x + 1},${y(0)} v${-(h - r)} q0,${-r} ${r},${-r} h${bw - 2 - 2 * r} q${r},0 ${r},${r} v${h - r} z` }));
    }
    // A date every 7 days, and the last day unless it would touch the previous label.
    if (k % 7 === 0 || (k === days.length - 1 && k % 7 >= 4)) {
      const t = svg("text", { x: x + bw / 2, y: H - 6, class: "tick", "text-anchor": "middle" });
      t.textContent = new Date(d.date).toLocaleDateString(undefined, { month: "short", day: "numeric" });
      chart.append(t);
    }
    // The hover target is the whole day column, larger than the bar.
    const hit = svg("rect", { x, y: T, width: bw, height: H - T - B, class: "hit", tabindex: "0", "aria-label": `${d.date}: ${d.added}` });
    const show = () => {
      tip.textContent = `${new Date(d.date).toLocaleDateString(undefined, { dateStyle: "medium" })}: ${d.added} uploaded`;
      tip.style.setProperty("--x", `${((x + bw / 2) / W) * 100}%`);
      tip.classList.remove("hidden");
    };
    hit.addEventListener("mouseenter", show);
    hit.addEventListener("focus", show);
    hit.addEventListener("mouseleave", () => tip.classList.add("hidden"));
    hit.addEventListener("blur", () => tip.classList.add("hidden"));
    chart.append(hit);
  });
  const table = el("details", { class: "chart-table" }, el("summary", { class: "small" }, "Show as a table"),
    el("table", { class: "list compact" }, el("thead", {}, el("tr", {}, el("th", {}, "Day"), el("th", { class: "num" }, "Uploaded"))),
      el("tbody", {}, ...days.filter((d) => d.added).map((d) => el("tr", {}, el("td", {}, d.date), el("td", { class: "num mono" }, String(d.added)))))));
  box.replaceChildren(el("div", { class: "chart-box" }, chart, tip), table);
}

function renderDue(due) {
  const box = document.getElementById("due");
  const items = due.upcoming.map((i) => el("li", {},
    el("a", { href: `/review/${i.extraction_id}` }, i.supplier || i.original_name || "(no name)"),
    el("span", { class: "mono" }, money(i.total, i.currency)),
    el("span", { class: "muted small" }, `due ${new Date(i.due_date).toLocaleDateString(undefined, { dateStyle: "medium" })}`)));
  box.replaceChildren(
    el("p", { class: "small" }, el("strong", {}, String(due.upcoming_count)), ` invoice${due.upcoming_count === 1 ? "" : "s"} due in the next ${due.horizon_days} days`),
    items.length ? el("ul", { class: "link-list due-list" }, ...items) : "",
    el("p", { class: "small" }, el("strong", {}, String(due.passed_count)), ` invoice${due.passed_count === 1 ? " has" : "s have"} a due date that has passed.`),
    el("p", { class: "muted small footnote" }, "Due dates as printed on the invoice (or corrected). DocuMind does not track payments, so a passed due date does not mean the invoice is unpaid."));
}

function docLink(e) {
  const name = e.original_name || "(no name)";
  return el("a", { href: `/review/${e.id}` }, e.parts > 1 ? `${name} · ${e.part + 1} of ${e.parts}` : name);
}

function renderAttention(rows) {
  const list = document.getElementById("attention");
  if (!rows.length) { list.replaceChildren(el("li", { class: "muted" }, "Nothing needs attention.")); return; }
  list.replaceChildren(...rows.map((e) => el("li", {}, docLink(e), pill(STATE_PILLS[e.state] || [e.state, "s-none"]),
    el("span", { class: "muted small" }, [e.summary.supplier_name, e.summary.total && money(e.summary.total, e.summary.currency)].filter(Boolean).join(" · ")),
    el("span", { class: "why small" }, reasonLine(e)))));
}

const ACTIONS = {
  confirm_field: "checked", correct_field: "corrected", approve: "approved", reject: "rejected",
  confirm_item: "checked a row on", correct_item: "corrected a row on", add_item: "added a row to", remove_item: "removed a row from",
  restore_item: "restored a row on", resolve_discrepancy: "resolved a discrepancy on", delete: "deleted",
};
function renderActivity(events) {
  const list = document.getElementById("activity");
  if (!events.length) { list.replaceChildren(el("li", { class: "muted" }, "No review activity yet.")); return; }
  list.replaceChildren(...events.map((e) => el("li", {},
    el("span", {}, el("strong", {}, e.reviewer), ` ${ACTIONS[e.action] || e.action} `,
      e.extraction_id ? el("a", { href: `/review/${e.extraction_id}` }, e.original_name || "a document") : el("span", { class: "muted" }, "a deleted document")),
    el("span", { class: "muted small", title: exact(e.at) }, ago(e.at)))));
}

function renderRecent(rows) {
  const body = document.getElementById("recent");
  if (!rows.length) { body.replaceChildren(emptyRow(6, "No documents yet: upload one on the Documents page.")); return; }
  body.replaceChildren(...rows.map((e) => el("tr", {},
    el("td", {}, docLink(e)), el("td", {}, KIND_NAMES[e.kind] || "—"), el("td", {}, e.summary.supplier_name || "—"),
    el("td", { class: "num mono" }, money(e.summary.total, e.summary.currency)),
    el("td", {}, pill(STATE_PILLS[e.state] || [e.state, "s-none"])),
    el("td", { class: "muted nowrap", title: exact(e.created_at) }, ago(e.created_at)))));
}

(async () => {
  const [overview, attention, events, recent] = await Promise.allSettled([
    getJSON("/v1/overview"),
    getJSON("/v1/extractions?latest=true&state=needs_review,in_review,retake,failed&limit=8"),
    getJSON("/v1/events?limit=8"),
    getJSON("/v1/extractions?latest=true&limit=8"),
  ]);
  if (overview.status === "fulfilled") {
    const o = overview.value;
    renderMetrics(o);
    document.getElementById("money").replaceChildren(moneyTable(o.money.filter((m) => m.kind === "invoice"), false));
    document.getElementById("other-money").replaceChildren(moneyTable(o.money.filter((m) => m.kind !== "invoice"), true));
    renderDaily(o.daily);
    renderDue(o.due_dates);
  } else {
    for (const id of ["metrics", "money", "other-money", "daily", "due"]) failed(document.getElementById(id), "the figures");
  }
  if (attention.status === "fulfilled") renderAttention(attention.value.extractions); else failed(document.getElementById("attention"), "the list");
  if (events.status === "fulfilled") renderActivity(events.value.events); else failed(document.getElementById("activity"), "the activity");
  if (recent.status === "fulfilled") renderRecent(recent.value.extractions); else document.getElementById("recent").replaceChildren(emptyRow(6, "Could not load the documents."));
})();
