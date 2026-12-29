# Stage 6.4 design: deployment on this laptop

**Status:** built and verified (2026-10-29, ADR-0042; runbook docs/runbooks/production.md):
`scripts/verify_prod.py` 17/17 over HTTPS, restore drill passed.
**Target (your decision):** this laptop only, production-like: a few named reviewers, HTTPS with a
local certificate, nothing reachable from the network.

## Where we are

The stack runs as a **development** setup:
- **No sign-in.** Anyone who can reach port 8077 can upload, read every document and its results,
  and, when no API key is set, edit and approve. With the key set, one shared key covers all writes,
  and the reviewer types their name. The audit trail records whatever name was typed.
- **Plain HTTP.**
- **Ports open on 127.0.0.1:** the database (55432) and the API (8077). The database password is
  `documind`, written in the compose file.
- **Backups:** the procedure exists and was verified (runbook), but nothing runs it.

## What 6.4 builds

### 1. Accounts, sessions, roles

- **Users** (migration 0005): username, password hash, role, disabled flag, created date.
  - Passwords are hashed with **Argon2id** (`argon2-cffi`, MIT licence, allowed by ADR-0019): a
    slow hash made for passwords, so a stolen database does not give the passwords away.
  - At least 12 characters; no other composition rules (current NIST advice).
- **Two roles:**
  - `reviewer`: upload, read, correct, approve, reject.
  - `admin`: everything a reviewer can do, plus delete documents, reprocess, and manage users.
  - **Every** page and endpoint needs a signed-in user, reading included. The only exceptions are
    the sign-in page and a health check.
- **Sessions:** a random 256-bit token in a cookie set to `HttpOnly`, `Secure` and
  `SameSite=Strict`.
  - Only a hash of the token is stored, so a stolen database cannot be used to sign in.
  - A session ends after 30 minutes idle or 12 hours at most, and at sign-out.
- **Cross-site requests:** besides `SameSite=Strict`, every request that changes something must
  carry the page's own origin. Another site cannot make your browser approve a document.
- **Brute force:** 5 failed sign-ins for one username lock it for 15 minutes. Failed sign-ins are
  logged, never with the password.
- **Audit:** review events and deletions record the **account**, not a typed name. Older events
  keep their typed names.
- **Managing users from the command line:**
  - `admin user add NAME --role reviewer`: the password is read from the keyboard, never from
    the command line;
  - `admin user passwd NAME`, `admin user disable NAME`, `admin user list`.
- **Scripts:** the shared `X-API-Key` stays for programs only, limited to **upload and read**.
  Reviewing needs a person signed in.
- **Development mode** stays as it is (`DOCUMIND_AUTH=off`, the default), so the tests and
  experiments keep working. The production file sets `DOCUMIND_AUTH=accounts`.

### 2. HTTPS and the edge: Caddy

- **Caddy 2** (Apache-2.0) is the only container with a published port: `127.0.0.1:8443`, as
  `https://documind.localhost:8443`.
- **`tls internal`:** Caddy creates its own small certificate authority and certificate. The
  browser warns until that authority's root certificate is trusted. Adding it to Windows'
  certificate store is a security setting I must not change myself: you would run the one command
  (I'll give it) or accept the warning.
- **At the edge:**
  - request body limit 25 MB (the API's own limit stays at 20 MB);
  - security headers: HSTS, `Content-Security-Policy` (scripts and styles only from DocuMind
    itself), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`;
  - HTTP compression;
  - access logs without query strings.

### 3. `compose.prod.yaml`

- **A separate Compose project, `documind-prod`,** with its own volumes. The development stack and
  its synthetic uploads stay apart, and stopping one never touches the other.
  - This needs your OK: the standing rule is "always `-p documind`". The new rule would be
    `-p documind` for development, `-p documind-prod` for production, and never anything else.
  - The other project's containers are never touched, either way.
- **Secrets** come from `var/prod.env`, which is never committed, made by
  `scripts/init_prod.py`: a random database password and a random API key. They are never
  written into the image or the compose file.
- **Ports:** none for the database or API. Only Caddy's 8443, bound to 127.0.0.1.
- **Containers:**
  - every service has `restart: unless-stopped`, memory caps (worker 4 GB, LLM 3 GB) and log
    rotation (10 MB x 3 files);
  - the API and worker have a read-only root filesystem, with `/tmp` in memory and blobs on their
    volume, and run as a non-root user, as now;
  - a pinned image tag, `documind/app:0.1.0`, not `dev`;
  - health checks on the database, the API (`/healthz`) and Caddy.
- **Settings:** DMY dates, LLM in `fill` mode (the profile you use now), 1 worker.

### 4. Scheduled backups

- A small `backup` container (the `postgres:18` image) runs at **02:30 every night**:
  - `pg_dump -Fc` of the database, plus a tar of the blobs, into `var/backups/` on the laptop;
  - each dump is checked to be readable (`pg_restore --list`); a failure is logged and makes the
    container unhealthy.
- **Retention:** 7 daily and 4 weekly backups.
- **Restore drill:** `scripts/restore_drill.py` restores the newest backup into a scratch database
  and compares the row counts. You run it monthly, and I run it once as part of the check below.
- **Limit:** the backups sit on the same disk. An off-laptop copy (a USB drive or a cloud folder)
  is your call, and it is not built here.

### 5. Verified from scratch

On this laptop: build, `init_prod.py`, create an admin and a reviewer, then `up`. Then check, as
automated tests where possible and by hand in the browser:
- HTTPS works with Caddy's certificate;
- without signing in, every page and endpoint refuses, and the sign-in page works;
- a reviewer can upload, correct and approve, and the history shows their account;
- a reviewer cannot delete (403); an admin can;
- an approval sent from another origin is refused;
- the 6th wrong password locks the account;
- the database and API ports are not reachable from the host;
- a backup appears, and the restore drill passes;
- the containers restart after a reboot of Docker.

Then a runbook, `docs/runbooks/production.md`, covers start, stop, users, certificates, backups,
restore and upgrades. ADR-0042 records the decisions.

## What it does not do

- **No access from other machines** (your target). Opening it to a network later means a real
  domain, a real certificate and firewall rules: a new decision.
- **No single sign-on, no two-factor sign-in, no password reset by email.** An admin resets
  passwords from the command line.
- **No high availability:** one machine, one database.

## Decisions for you

1. **The production stack as its own Compose project `documind-prod`** (recommended), or replace
   the development stack under `-p documind`.
2. **The local certificate:** you trust Caddy's root certificate yourself with one command
   (recommended, no warnings), or accept the browser warning.
3. **The API key for scripts:** upload and read only (recommended), or remove it.
