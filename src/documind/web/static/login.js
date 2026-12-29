// Sign-in page (Stage 6.4). After signing in, back to the page that asked (same site only).
"use strict";

function nextPage() {
  const next = new URLSearchParams(location.search).get("next") || "/";
  // Only a page on this site. Resolve it the way the browser will, then compare origins: a
  // prefix check let "/\evil.example" and "/\t/evil.example" through, which browsers read as
  // "//evil.example" (audit F-17).
  try {
    const target = new URL(next, location.origin);
    if (target.origin === location.origin) {
      return target.pathname + target.search + target.hash;
    }
  } catch (_) {
    // not a URL at all: fall through to the home page
  }
  return "/";
}

document.getElementById("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const msg = document.getElementById("msg");
  msg.className = "message";
  msg.textContent = "Signing in…";
  const response = await fetch("/v1/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: document.getElementById("username").value,
      password: document.getElementById("password").value,
    }),
  });
  if (response.ok) { location.assign(nextPage()); return; }
  const problem = await response.json().catch(() => ({}));
  document.getElementById("password").value = "";
  msg.className = "message s-bad";
  msg.textContent = problem.title || "Sign-in failed";
});
