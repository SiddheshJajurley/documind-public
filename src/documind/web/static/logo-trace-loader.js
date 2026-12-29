// <logo-trace-loader>: the DocuMind logo traced by a moving stroke while something loads, then
// closed into a full outline and filled in. Plain custom element, no shadow DOM: its CSS lives
// in logo-trace-loader.css because the production CSP forbids inline <style> and style="".
//
// Attributes (the TSX spec's props):
//   loading                   present while work is running; removing it starts the finish
//   complete                  present when the work is done (same as removing `loading`)
//   size="48"                 width and height in px, fixed from the first render
//   stroke-width="2"          in viewBox units
//   loop-duration-seconds     one lap of the tracing segment (default 1.4)
//   fill-fade-seconds         fade-in of the filled logo (default 0.35)
//   aria-label                spoken label (default "Loading")
// Finished: fires a "done" event exactly once per finish, and calls the `onDone` property
// if one is set. Phases follow data-phase: loop -> closingOutline -> fadingFill -> done.
"use strict";

(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";

  const LOGO_VIEW_BOX = "0 0 48 48";
  // One continuous contour: a page with its top-right corner folded.
  const TRACE_PATH = "M12 4H30L40 14V42A2 2 0 0 1 38 44H12A2 2 0 0 1 10 42V6A2 2 0 0 1 12 4Z";
  // Filled logo. The holes (fold crease, three text lines) are cut out with evenodd.
  const FILL_PATHS = [
    TRACE_PATH +
      "M30 7.5V14H36.5Z" +
      "M16 21H32V23.5H16Z" +
      "M16 27H32V29.5H16Z" +
      "M16 33H26V35.5H16Z",
  ];

  const CLOSE_OUTLINE_SECONDS = 0.4;
  // The finish is driven by timers, not by animationend/transitionend, so it still ends if a
  // transition never runs (hidden tab, element not rendered, reduced motion).
  const TIMER_SLACK_MS = 50;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  function number(value, fallback) {
    const parsed = Number.parseFloat(value ?? "");
    return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  }

  class LogoTraceLoader extends HTMLElement {
    static observedAttributes = [
      "loading", "complete", "size", "stroke-width",
      "loop-duration-seconds", "fill-fade-seconds", "aria-label",
    ];

    constructor() {
      super();
      this.onDone = null;
      this._svg = null;
      this._timers = [];
      this._doneFired = false;
    }

    connectedCallback() {
      if (!this._svg) this._render();
      this._sync();
    }

    disconnectedCallback() {
      this._clearTimers();
    }

    attributeChangedCallback() {
      if (this._svg) this._sync();
    }

    get phase() {
      return this._svg ? this._svg.dataset.phase : "loop";
    }

    _render() {
      const size = String(number(this.getAttribute("size"), 48));
      const svg = svgEl("svg", {
        class: "ltl", role: "status", viewBox: LOGO_VIEW_BOX, width: size, height: size,
        "data-phase": "loop",
      });
      const stroke = {
        d: TRACE_PATH, pathLength: "1", fill: "none", stroke: "currentColor",
        "stroke-linecap": "round", "stroke-linejoin": "round",
      };
      const fill = svgEl("g", { class: "ltl-fill", fill: "currentColor", "fill-rule": "evenodd" });
      for (const d of FILL_PATHS) fill.append(svgEl("path", { d }));
      svg.append(
        svgEl("path", { ...stroke, class: "ltl-track" }),
        svgEl("path", { ...stroke, class: "ltl-outline" }),
        svgEl("path", { ...stroke, class: "ltl-segment" }),
        fill,
      );
      this._svg = svg;
      this.replaceChildren(svg);
    }

    _sync() {
      const svg = this._svg;
      const size = String(number(this.getAttribute("size"), 48));
      svg.setAttribute("width", size);
      svg.setAttribute("height", size);
      svg.setAttribute("aria-label", this.getAttribute("aria-label") || "Loading");
      for (const path of svg.querySelectorAll("path[stroke]")) {
        path.setAttribute("stroke-width", String(number(this.getAttribute("stroke-width"), 2)));
      }
      // CSSOM custom properties are allowed under the CSP (only style attributes are not).
      svg.style.setProperty("--ltl-loop", `${number(this.getAttribute("loop-duration-seconds"), 1.4)}s`);
      svg.style.setProperty("--ltl-close", `${CLOSE_OUTLINE_SECONDS}s`);
      svg.style.setProperty("--ltl-fade", `${this._fadeSeconds()}s`);

      const finished = this.hasAttribute("complete") || !this.hasAttribute("loading");
      if (!finished) {
        if (this.phase !== "loop") this._restart();
        svg.setAttribute("aria-busy", "true");
      } else if (this.phase !== "done" && !this._timers.length) {
        // Also resumes a finish that a disconnect cut short.
        this._finish();
      }
    }

    _fadeSeconds() {
      return number(this.getAttribute("fill-fade-seconds"), 0.35);
    }

    _restart() {
      this._clearTimers();
      this._doneFired = false;
      this._setPhase("loop");
    }

    _finish() {
      this._svg.removeAttribute("aria-busy");
      if (reducedMotion.matches) {
        this._setPhase("done");
        this._fireDone();
        return;
      }
      this._setPhase("closingOutline");
      const closeMs = CLOSE_OUTLINE_SECONDS * 1000;
      this._later(closeMs, () => this._setPhase("fadingFill"));
      this._later(closeMs + this._fadeSeconds() * 1000 + TIMER_SLACK_MS, () => {
        this._setPhase("done");
        this._fireDone();
      });
    }

    _setPhase(phase) {
      this._svg.dataset.phase = phase;
    }

    _fireDone() {
      if (this._doneFired) return;
      this._doneFired = true;
      this.dispatchEvent(new Event("done"));
      if (typeof this.onDone === "function") this.onDone();
    }

    _later(ms, fn) {
      this._timers.push(window.setTimeout(fn, ms));
    }

    _clearTimers() {
      for (const t of this._timers) window.clearTimeout(t);
      this._timers = [];
    }
  }

  if (!customElements.get("logo-trace-loader")) {
    customElements.define("logo-trace-loader", LogoTraceLoader);
  }
})();
