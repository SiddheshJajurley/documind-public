// The application shell (design-system/MASTER.md §9): the sidebar with the product areas that
// exist today, the menu button that opens it as a drawer below 1024 px, and the count of
// documents waiting for review. Loaded after session.js on every page but sign-in. Areas without
// a backend (vendors, payments, accounting…) are not listed: no link goes nowhere.
"use strict";

(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  // 24 × 24 line icons (stroke only), drawn as SVG paths: no icon font, nothing external.
  const ICONS = {
    overview: "M4 13h6V4H4zM14 20h6v-9h-6zM14 8h6V4h-6zM4 20h6v-3H4z",
    documents: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
    approvals: "M9 12l2 2 4-4M12 3l8 4v5c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V7z",
    audit: "M12 8v4l3 2M3 12a9 9 0 1 0 3-6.7M3 4v4h4",
  };
  const AREAS = [
    { id: "overview", label: "Overview", href: "/" },
    { id: "documents", label: "Documents", href: "/documents", sub: [
      ["All documents", "/documents"], ["Invoices", "/documents?kind=invoice"], ["Receipts", "/documents?kind=receipt"],
      ["Credit notes", "/documents?kind=credit_note"], ["Other documents", "/documents?kind=other"],
    ] },
    { id: "approvals", label: "Approvals", href: "/approvals", count: true },
  ];
  const ADMIN = [{ id: "audit", label: "Audit log", href: "/audit" }];

  function node(tag, attrs = {}, ...children) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (v != null) (k === "class" ? (n.className = v) : n.setAttribute(k, v));
    n.append(...children);
    return n;
  }
  function icon(name) {
    const svg = document.createElementNS(SVG_NS, "svg");
    for (const [k, v] of Object.entries({ width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
      "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, v);
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", ICONS[name]);
    svg.append(path);
    return svg;
  }

  // Which link is the current page: the path, and for Documents also the kind filter.
  function current(href) {
    const url = new URL(href, location.origin);
    if (url.pathname !== location.pathname) return false;
    if (url.pathname !== "/documents") return true;
    return (url.searchParams.get("kind") || "") === (new URLSearchParams(location.search).get("kind") || "");
  }

  function link(area) {
    // A document's review page belongs to Documents.
    const here = current(area.href) || (area.sub && area.sub.some(([, h]) => current(h)))
      || (area.id === "documents" && location.pathname.startsWith("/review/"));
    const a = node("a", { href: area.href, class: `nav-link${here ? " here" : ""}`, "aria-current": here ? "page" : null },
      icon(area.id), node("span", { class: "nav-label" }, area.label));
    if (area.count) a.append(node("span", { class: "nav-count", id: `nav-count-${area.id}` }));
    const item = node("li", {}, a);
    if (area.sub && location.pathname === "/documents") {
      item.append(node("ul", { class: "nav-sub" }, ...area.sub.map(([label, href]) => node("li", {},
        node("a", { href, class: `nav-sublink${current(href) ? " here" : ""}`, "aria-current": current(href) ? "page" : null }, label)))));
    }
    return item;
  }

  function build() {
    const nav = document.getElementById("sidebar");
    if (!nav) return;
    const logo = document.createElementNS(SVG_NS, "svg");
    for (const [k, v] of Object.entries({ width: 22, height: 22, viewBox: "0 0 48 48", "aria-hidden": "true" })) logo.setAttribute(k, v);
    const mark = document.createElementNS(SVG_NS, "path");
    mark.setAttribute("fill", "currentColor");
    mark.setAttribute("fill-rule", "evenodd");
    mark.setAttribute("d", "M12 4H30L40 14V42A2 2 0 0 1 38 44H12A2 2 0 0 1 10 42V6A2 2 0 0 1 12 4ZM30 7.5V14H36.5ZM16 21H32V23.5H16ZM16 27H32V29.5H16ZM16 33H26V35.5H16Z");
    logo.append(mark);
    nav.replaceChildren(
      node("a", { class: "side-brand", href: "/" }, logo, node("span", { class: "nav-label" }, "DocuMind")),
      node("ul", { class: "nav-list" }, ...AREAS.map(link)),
      node("p", { class: "nav-heading nav-label" }, "Administration"),
      node("ul", { class: "nav-list" }, ...ADMIN.map(link)),
    );
    // Below 1024 px the sidebar is a drawer, opened by the menu button in the top bar.
    const button = document.getElementById("menu-button");
    const close = () => { document.body.classList.remove("nav-open"); button?.setAttribute("aria-expanded", "false"); };
    button?.addEventListener("click", () => {
      const open = document.body.classList.toggle("nav-open");
      button.setAttribute("aria-expanded", String(open));
      if (open) nav.querySelector("a")?.focus();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("nav-open")) { close(); button?.focus(); } });
    document.getElementById("scrim")?.addEventListener("click", close);
    // On a phone the account and the theme switch move into the drawer, which leaves the top bar
    // to the title. session.js adds the account later, so they are placed again once it is there.
    const header = document.querySelector("header");
    const phone = matchMedia("(max-width: 767px)");
    const place = () => {
      const who = document.querySelector(".who"), theme = document.querySelector(".theme-switch");
      if (who) phone.matches ? nav.append(who) : header.insertBefore(who, header.querySelector(".note"));
      if (theme) (phone.matches ? nav : header).append(theme);
    };
    phone.addEventListener("change", place);
    place();
    SESSION_READY.then(place, () => {});
    loadCount();
  }

  // Waiting for review: the server's count over every document's latest reading.
  async function loadCount() {
    try {
      await SESSION_READY;
      const response = await fetch("/v1/extractions?latest=true&state=needs_review,in_review&limit=1");
      if (!response.ok) return;
      const { total } = await response.json();
      const badge = document.getElementById("nav-count-approvals");
      if (badge && total) { badge.textContent = String(total); badge.title = `${total} waiting for review`; }
    } catch { /* the count is a convenience: the page works without it */ }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();
