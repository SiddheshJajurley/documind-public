// Who is signed in (Stage 6.4). Loaded before each page's own script: with accounts on, a page
// without a session goes to the sign-in page, and the header shows the account and "Sign out".
"use strict";

let SESSION = { auth: "off", username: null, role: null };

function signIn() {
  location.assign(`/login?next=${encodeURIComponent(location.pathname)}`);
}

const SESSION_READY = (async () => {
  const response = await fetch("/v1/session");
  if (response.status === 401) { signIn(); return new Promise(() => {}); }
  if (response.ok) SESSION = await response.json();
  if (SESSION.auth !== "accounts") return;
  const header = document.querySelector("header");
  const who = document.createElement("span");
  who.className = "who";
  who.append(`Signed in as ${SESSION.username} (${SESSION.role})`);
  const out = document.createElement("button");
  out.type = "button";
  out.textContent = "Sign out";
  out.addEventListener("click", async () => {
    await fetch("/v1/session", { method: "DELETE" });
    location.assign("/login");
  });
  who.append(out);
  const note = header.querySelector(".note");
  header.insertBefore(who, note);
})();
