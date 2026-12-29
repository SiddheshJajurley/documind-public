# ADR-0070: A wrong authentication configuration stops start-up; production requires the safe settings

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-11-14

## Context

ADR-0042 added accounts (`DOCUMIND_AUTH=accounts`). The API compared the value with
`"accounts"`, and anything else meant sign-in off. Checked on `main`: with `DOCUMIND_AUTH=account`
the API started, and an anonymous `GET /v1/session` answered `200 {"auth": "off"}`; review writes
and deletions were then protected only by the optional API key. Nothing told a production
deployment from a development one, so nothing could insist on the safe settings.

## Decision

- `AppConfig.check()` runs whenever a configuration is made (API and worker alike, and again in
  `create_app`), and raises `ConfigError` naming the variable, never a secret value:
  - `DOCUMIND_AUTH` must be exactly `off` or `accounts`;
  - `DOCUMIND_ENV` must be `development` (the default) or `production`;
  - accounts need an `http(s)://` public origin.
- In production: accounts; an `https://` public origin; Secure cookies; a database URL without
  the development password; an API key, when one is set, of at least 32 characters
  (`scripts/init_prod.py` makes 43).
- `compose.prod.yaml` sets `DOCUMIND_ENV=production`. The current production settings pass (checked
  without printing them).
- The API logs a warning whenever it starts with sign-in off.

Unchanged, and reviewed: sessions are random tokens stored as sha256 hashes (no signing secret),
ending after 30 idle minutes, 12 hours, sign-out, a password change or disabling the account;
cookies are HttpOnly, SameSite=Strict, Secure by default; five wrong passwords lock an account
for a while; writes with a session cookie must come from the public origin. **HTTPS is Caddy's
job**; the application requires an https:// origin in production but does not terminate TLS.

## Consequences

- A typo in the production configuration fails start-up of both the API and the worker, with
  a message naming the variable.
- Development is unchanged (`off` stays the default, with a warning in the log).

## Verified by

`tests/unit/test_config_auth.py` (unknown modes, production rules, a configuration forced past
the check, the worker refusing to start) and four new tests in
`tests/integration/test_accounts.py` (a token replayed after sign-out, a forged token, the
absolute limit, every protected route without a session).
