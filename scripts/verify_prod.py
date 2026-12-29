"""Check the production stack from the outside, over HTTPS (Stage 6.4, docs/runbooks/production.md).

    python scripts/verify_prod.py

Needs the stack up (compose.prod.yaml), Caddy's root certificate in var/caddy-root.crt
(the runbook copies it out) and two test accounts whose passwords are in
var/prod-test-accounts.env (ADMIN_TEST_PASSWORD, REVIEWER_TEST_PASSWORD; never printed). Uploads
one generated invoice and deletes it at the end. Prints one line per check; exit 1 if any fails.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from documind.synth.invoice import make_invoice

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://documind.localhost:8443"
COMPOSE = ["docker", "compose", "-p", "documind-prod", "-f", "compose.prod.yaml",
           "--env-file", "var/prod.env"]  # fmt: skip
results: list[tuple[str, bool]] = []
BACKUP_MAX_HOURS = 26  # as the backup service's own health check (compose.prod.yaml)


def backup_fresh(backups: Path | None = None, now: float | None = None) -> bool:
    """Sprint 1, S1: a backup succeeded recently and none has failed since. Before, the backup
    service could go days without a backup and still show as healthy."""
    import datetime as dt  # noqa: PLC0415

    folder = backups or ROOT / "var" / "backups"
    if (folder / "LAST_ERROR").exists() or not (folder / "LAST_OK").is_file():
        return False
    stamp = (folder / "LAST_OK").read_text().strip().replace("Z", "+00:00")
    age = (now or time.time()) - dt.datetime.fromisoformat(stamp).timestamp()
    return 0 <= age < BACKUP_MAX_HOURS * 3600


def check(name: str, ok: bool) -> None:
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name, flush=True)


def secrets() -> dict[str, str]:
    lines = (ROOT / "var" / "prod-test-accounts.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


_getaddrinfo = socket.getaddrinfo


def _resolve(host, *args, **kwargs):
    # Browsers resolve *.localhost to this computer themselves; Windows' resolver does not.
    # The certificate is still checked against the name documind.localhost.
    return _getaddrinfo("127.0.0.1" if host == "documind.localhost" else host, *args, **kwargs)


socket.getaddrinfo = _resolve


def client() -> httpx.Client:
    transport = httpx.HTTPTransport(verify=str(ROOT / "var" / "caddy-root.crt"))
    return httpx.Client(base_url=BASE, transport=transport, timeout=60)


def sign_in(c: httpx.Client, user: str, password: str) -> httpx.Response:
    return c.post(
        "/v1/session", json={"username": user, "password": password}, headers={"Origin": BASE}
    )


def main() -> int:
    pw = secrets()
    anon = client()
    r = anon.get("/", follow_redirects=False)
    check("HTTPS with Caddy's certificate; / without a session goes to sign-in",
          r.status_code == 303 and r.headers["location"].startswith("/login"))  # fmt: skip
    check("the API refuses without a session", anon.get("/v1/extractions").status_code == 401)
    headers = anon.get("/login").headers
    check(
        "security headers (CSP, HSTS, frame, nosniff, referrer)",
        "frame-ancestors 'none'" in headers.get("content-security-policy", "")
        and "max-age" in headers.get("strict-transport-security", "")
        and headers.get("x-frame-options") == "DENY"
        and headers.get("x-content-type-options") == "nosniff"
        and headers.get("referrer-policy") == "same-origin",
    )
    check("no Server header", "server" not in headers)

    reviewer = client()
    signed = sign_in(reviewer, "reviewer-test", pw["REVIEWER_TEST_PASSWORD"])
    check("the reviewer signs in", signed.status_code == 200)
    up = reviewer.post(
        "/v1/documents",
        files={"file": ("verify-invoice.pdf", make_invoice(64_001).pdf)},
        headers={"Origin": BASE},
    )
    check("upload over HTTPS", up.status_code == 202)
    xid = up.json()["id"]
    for _ in range(90):
        x = reviewer.get(f"/v1/extractions/{xid}").json()
        if x["status"] in ("succeeded", "failed", "rejected"):
            break
        time.sleep(2)
    check("the worker processed it (read-only filesystem)", x["status"] == "succeeded")
    edit = reviewer.patch(
        f"/v1/extractions/{xid}/fields/supplier_name",
        json={"expected_version": x["version"], "confirm": True, "reviewer": "someone-else"},
        headers={"Origin": BASE},
    )
    check("the reviewer confirms a field", edit.status_code == 200)
    cross = reviewer.post(
        f"/v1/extractions/{xid}/approve",
        json={"expected_version": edit.json()["version"]},
        headers={"Origin": "https://evil.example"},
    )
    check("an approval from another origin is refused", cross.status_code == 403)
    approve = reviewer.post(
        f"/v1/extractions/{xid}/approve",
        json={"expected_version": edit.json()["version"]},
        headers={"Origin": BASE},
    )
    check("the reviewer approves", approve.status_code == 200)
    events = reviewer.get(f"/v1/extractions/{xid}/events").json()["events"]
    check("the audit trail names the account, not the typed name",
          {e["reviewer"] for e in events} == {"reviewer-test"})  # fmt: skip
    gone = reviewer.delete(f"/v1/documents/{x['document_id']}", headers={"Origin": BASE})
    check("a reviewer cannot delete (403)", gone.status_code == 403)

    admin = client()
    sign_in(admin, "admin-test", pw["ADMIN_TEST_PASSWORD"])
    gone = admin.delete(f"/v1/documents/{x['document_id']}", headers={"Origin": BASE})
    check("an admin deletes", gone.status_code == 200)

    key = client()
    env = dict(
        line.split("=", 1)
        for line in (ROOT / "var" / "prod.env").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    k = {"X-API-Key": env["DOCUMIND_API_KEY"]}
    check("the API key reads", key.get("/v1/extractions", headers=k).status_code == 200)
    check("the API key cannot approve",
          key.post(f"/v1/extractions/{xid}/approve", json={"expected_version": 1},
                   headers=k).status_code == 403)  # fmt: skip

    lock = client()
    codes = [sign_in(lock, "admin-test", "a wrong password!").status_code for _ in range(5)]
    locked = sign_in(lock, "admin-test", pw["ADMIN_TEST_PASSWORD"]).status_code
    check("5 wrong passwords lock the account (the right one is then refused)",
          codes == [401] * 5 and locked == 401)  # fmt: skip
    subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "psql", "-U", "documind", "-d", "documind", "-c",
         "UPDATE users SET locked_until = NULL WHERE username = 'admin-test'"],
        cwd=ROOT, capture_output=True, check=True,
    )  # fmt: skip

    ports = subprocess.run(
        ["docker", "ps", "--filter", "label=com.docker.compose.project=documind-prod",
         "--format", "{{.Names}} {{.Ports}}"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    published = [line for line in ports.splitlines() if "->" in line]
    check("only Caddy publishes a port, on 127.0.0.1",
          len(published) == 1 and "caddy" in published[0]
          and "127.0.0.1:8443->" in published[0])  # fmt: skip

    check(f"the last backup succeeded less than {BACKUP_MAX_HOURS} hours ago", backup_fresh())

    failed = [n for n, ok in results if not ok]
    print(json.dumps({"checks": len(results), "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
