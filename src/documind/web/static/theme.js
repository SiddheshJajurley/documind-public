// Light, dark or system theme. Loaded in <head> (not deferred) so the stored choice is applied
// before the first paint, with no flash; the switch itself is added to the header once it exists.
// Light is the default (the product blueprint, 2026-11-15). The choice lives in this browser only.
"use strict";

(() => {
  const KEY = "documind.theme";
  const THEMES = [["light", "Light"], ["dark", "Dark"], ["system", "System"]];
  function read() {
    try { return localStorage.getItem(KEY); } catch { return null; }
  }
  function apply(theme) {
    document.documentElement.dataset.theme = THEMES.some(([t]) => t === theme) ? theme : "light";
  }
  apply(read());

  document.addEventListener("DOMContentLoaded", () => {
    const header = document.querySelector("header");
    if (!header) return;
    const group = document.createElement("div");
    group.className = "theme-switch";
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", "Theme");
    for (const [theme, label] of THEMES) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.dataset.theme = theme;
      button.addEventListener("click", () => {
        apply(theme);
        try { localStorage.setItem(KEY, theme); } catch { /* private mode: this page only */ }
        sync();
      });
      group.append(button);
    }
    const sync = () => {
      for (const b of group.children) b.setAttribute("aria-pressed", String(b.dataset.theme === document.documentElement.dataset.theme));
    };
    sync();
    header.append(group);
  });
})();
