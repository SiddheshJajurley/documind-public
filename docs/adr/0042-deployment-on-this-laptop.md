# ADR-0042: Deployment on this laptop: accounts, HTTPS through Caddy, a separate production stack

- **Status:** Accepted (your decision, 2026-10-28: "build 6.4 as designed with the recommended
  choices (separate project documind-prod; I trust Caddy's root certificate myself; API key upload
  and read only)")
- **Date:** 2026-10-29

## Context

The stack ran as a development setup: no sign-in, plain HTTP, the database and API published on
127.0.0.1 with a fixed password, typed reviewer names, and backups by hand. Target: this laptop
only, a few named reviewers (docs/DEPLOYMENT_DESIGN.md).

## Decision

1. **Accounts** (migration 0005, `documind/accounts.py`, `DOCUMIND_AUTH=accounts`):
   - Argon2id password hashes, at least 12 characters;
   - 5 wrong passwords lock the account for 15 minutes, with one answer for every failure;
   - sessions are a random 256-bit cookie token (`HttpOnly`, `Secure`, `SameSite=Strict`), stored
     only as a hash, and end after 30 minutes idle or 12 hours;
   - roles `reviewer` and `admin` (admins also delete);
   - every page and endpoint needs a session, except sign-in, `/healthz` and static files;
   - a write sent with the cookie must carry `Origin: DOCUMIND_PUBLIC_ORIGIN`;
   - the audit trail records the account, and typed names are ignored;
   - users are managed with `admin user add|passwd|disable|enable|list`.
   Development mode (`DOCUMIND_AUTH=off`) is unchanged.
2. **The API key** is a program's: upload and read only.
3. **Caddy 2.11.7** (pinned by digest) is the only way in, at `https://documind.localhost:8443` on
   127.0.0.1:
   - `tls internal`, a local certificate authority whose root you trust yourself;
   - a 25 MB request limit, compression;
   - security headers: a strict CSP with no inline script or style, HSTS, `frame-ancestors 'none'`,
     `nosniff`, `same-origin` referrer;
   - access logs without query strings, cookies or keys.
   The pages' inline styles moved to CSS classes for the CSP.
4. **`compose.prod.yaml`, project `documind-prod`** (its own volumes):
   - secrets in `var/prod.env` (`scripts/init_prod.py`), never in the image or the file;
   - no published port except Caddy's;
   - the API and worker run on a read-only root filesystem with no new privileges, as a non-root
     user;
   - memory caps, `restart: unless-stopped`, log rotation, health checks, and pinned images
     (`documind/app:0.1.0`).
5. **Backups** (a `postgres:18` container running `docker/prod/backup.sh`):
   - every night at 02:30 local time, a database dump checked with `pg_restore --list`, plus a tar
     of the stored files, into `var/backups`;
   - 7 daily and 4 weekly backups are kept;
   - `scripts/restore_drill.py` restores the newest backup into a scratch database and compares
     row counts.

## Consequences

- **Verified from scratch on 2026-10-28/29:**
  - `scripts/verify_prod.py` passes 17/17 checks over HTTPS: sign-in required; security headers;
    upload, OCR on the read-only filesystem, confirm and approve as `reviewer-test`, with the trail
    naming the account; a cross-origin approval refused (403); a reviewer cannot delete, an admin
    can; the API key reads but cannot approve; the lockout works; only Caddy publishes a port.
  - The restore drill passed: the counts of the backup restored into a scratch database equal the
    live counts.
  - 11 account tests against PostgreSQL.
- **Not tested:** a restart of Docker itself (it would also restart other projects' containers).
  The restart policies are set and were checked with `docker inspect`.
- **The rule changes:** `-p documind` for development, `-p documind-prod` for production, nothing
  else.
- **Limits:**
  - no access from other machines, no single sign-on or two-factor sign-in, no password reset by
    email;
  - backups stay on the same disk;
  - the browser warns until you trust Caddy's root certificate (runbook, step 4).
