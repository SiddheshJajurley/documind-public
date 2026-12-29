# Security and financial invariants

Commit `7fb08d4`. Each invariant is checked against the code path that should enforce it. Finding IDs (F-nn) refer to [FULL_APPLICATION_AUDIT.md](FULL_APPLICATION_AUDIT.md).

## Financial invariants

| # | Invariant | Verdict | Where it is enforced / where it fails |
|---|---|---|---|
| 1 | Machine-extracted values are never silently overwritten | **Partly holds** | Holds for people: review writes go to `reviewed` / `reviewed_items`, never `result` (`review.py`, `verification/items.py`). **Fails for the worker:** a re-run job rewrites `result` under a reviewed or approved row (F-01) |
| 2 | Original documents remain immutable and hash-verifiable | **Partly holds** | Content-addressed, atomic writes, never updated, unique `documents.sha256`, locked removal (ADR-0068). But no read path re-verifies the hash, and re-uploading the authentic bytes does not repair a damaged file; only manual `fsck` detects tampering (F-24). Approval is not tied to a hash of what was approved (F-12) |
| 3 | Human corrections preserve provenance | **Partly holds** | Each correction records `{value, state, by, at, note}`. Each event records reviewer, time, old, new and `machine_value` (migration 0008). With accounts on, the reviewer comes from the session. The reason is optional for corrections; with auth off, the reviewer name is whatever was typed |
| 4 | Critical discrepancies block approval on the server | **Partly holds** | `approve` recomputes discrepancies and rules inside the lock, and an override cannot close a critical discrepancy. Weakened by: retyping the machine's number closes a critical discrepancy with no reason (F-07); review re-checks the total without printed adjustments, so a flagged total passes (F-04); a resolution survives changes to the other operands (F-31); automatically accepted documents never pass through the engine (F-28) |
| 5 | A reviewer cannot bypass approval rules through direct API calls | **Partly holds** | Refused: approving with an open critical discrepancy (422), editing after a decision (409), a stale version (409), the API key reviewing (403), cross-origin writes (403). Not prevented: one person resolving, overriding and approving alone (F-08); F-07; F-04 |
| 6 | Stale writes are rejected | **Holds for the API, fails for the worker** | Every review write uses `expected_version`, takes a row lock (FOR UPDATE) and runs a version-conditioned UPDATE. The worker's `finish` neither checks nor bumps `version` (F-01) |
| 7 | Audit events are append-only | **Partly holds** | A trigger refuses UPDATE and DELETE unless `documind.purge='on'`. That setting needs no privilege, TRUNCATE is not covered, and the app is a superuser (F-09). `fsck --repair` purges trails with no tombstone (F-10). Migration downgrades drop audit content (F-25). Retention and deletion remove approved trails (F-11) |
| 8 | Exact decimal arithmetic, currency-aware precision | **Partly holds** | Decimal is used in parsing, rules, edits, discrepancies and reporting; JSON stores strings; no float money in the UI. **Not currency-aware:** reviewer input is forced to 2 decimals and silently rounded (`12.345` KWD → 12.34) (F-21). The LLM bridge uses `float` for proposals (low risk: answers are limited to amounts printed on the page) |
| 9 | Different currencies are never summed without explicit FX | **Mostly holds** | `money_totals` groups by kind, currency and state. Documents with no stated currency are summed together, for example US$ and A$ receipts that both print only `$` (F-32) |
| 10 | No payment can be executed without explicit human authorisation | **Not applicable** | No payment feature exists (`reporting.py`: "DocuMind tracks no payments"). Note: "approved" is not yet safe to drive payments (F-01, F-08, F-28) |
| 11 | A change to an approved payment instruction invalidates its approval | **Not applicable** | No payment instructions. The nearest analogue fails: a worker rewrite does not invalidate an approval (F-01) |
| 12 | Journal posting is idempotent; posted entries are immutable | **Not applicable** | No journal, ledger or posting code |
| 13 | Tenant boundaries are enforced in every data-access path | **Not applicable** | Single-tenant: no tenant or owner column, every reviewer sees every document (F-50). This is an architectural gap for a multi-organisation platform, not a defect |

**Before anything downstream** (export to accounts payable, payment, posting) treats "approved" as authoritative, invariants 1, 4, 5 and 6 must hold fully: F-01, F-04, F-07, F-08, F-12 and F-28.

## Security review

### Access in accounts mode (production)

| Route | Anonymous | API key | Reviewer | Admin | Assessment |
|---|---|---|---|---|---|
| `POST /v1/session` | allowed (Origin required) | — | — | — | Intended; unthrottled (F-16) |
| `GET /v1/session`, `GET /v1/extractions*`, `GET /v1/documents/{id}` | 401 | read | read | read | OK |
| `GET /v1/events` (whole audit trail with values) | 401 | **read** | read | read | The key's reach is broad (F-20) |
| `GET /v1/documents/{id}/file` (original download) | 401 | **read** | read | read | The key can download every original (F-20) |
| `GET /v1/extractions/stream` (SSE) | 401 | read | read | read | Checked once at connect; uncapped (F-15) |
| `POST /v1/documents` | 401 | allowed | allowed (same origin) | allowed | OK; no quota (F-42) |
| Review writes (`PATCH` fields and items, resolve, approve, reject) | 401 | 403 | allowed (same origin) | allowed | OK; see F-08 |
| `DELETE /v1/documents/{id}` | 401 | 403 | 403 | allowed (same origin) | OK; reason optional (F-11) |
| `/metrics` | 401 | **403** | allowed | allowed | No machine can scrape it (F-27) |
| Pages, `/docs`, `/openapi.json` | redirect to sign-in | 403 | allowed | allowed | OK |
| `/healthz`, `/login`, `/static/*` | allowed | allowed | allowed | allowed | Intended |
| Unknown path | 401 or redirect | 403 | 404 | 404 | Fails closed |

### Verified controls

- **Configuration fails closed (ADR-0070).** Production refuses auth off, a non-https origin, insecure cookies, the development database password, and keys under 32 characters.
- **The middleware is outermost.** Only four exemptions exist, routing and auth use the same path, and traversal through `/static` is refused.
- **CSRF:** an exact Origin match on every cookie-authenticated write, sign-in included. A missing Origin is refused, and there is no CORS.
- **Sessions:**
  - 256-bit random tokens, stored as SHA-256;
  - fresh on each sign-in (no fixation);
  - idle 30 min, absolute 12 h;
  - revoked on password change or disable.
- **Login gives one uniform answer,** and an unknown user still costs one hash.
- **Downloads:**
  - `attachment`, with `nosniff` and `no-store`;
  - filename percent-encoded (no header injection);
  - media type from the stored, sniffed value.
- **Application logs:** extras are allowlisted, exception messages are never logged, and query strings are stripped from the app's access line.
- **No user-controlled outbound URL:** `DOCUMIND_LLM_URL` comes from the environment only.
- **Hostile input:** sandboxed parsing (timeout, memory limit on Linux), page and pixel guards, and size limits.
- **Supply chain:** images pinned by digest, a locked install with hashes, and a non-root, read-only app container.
- **CSP:** no inline script, `frame-ancestors 'none'`, HSTS.

### Security findings

**P2:**
- **F-15:** SSE resource exhaustion; streams outlive sign-out.
- **F-16:** sign-in Argon2 DoS and targeted lockout.
- **F-17:** open redirect after sign-in.
- **F-18:** query strings logged by Caddy.
- **F-19:** runtime CVE, plus no scheduled scans.
- **F-20:** unscoped shared API key.
- **F-22:** a 422 on sign-in echoes the submitted password.

**P3:**
- **F-38:** internal error text exposed.
- **F-42:** upload buffering.
- **F-46:** security events unattributed.
- **F-47:** container hardening and secrets in the environment.
- **F-49:** auth-off Host check.

**Gaps:**
- **F-09:** the audit can be bypassed by holders of the database credential.
- **F-27:** no monitoring or alerting.
- **F-50:** no tenant isolation.

### Threat-model drift

`docs/THREAT_MODEL.md` T-LOG-1 says document-derived values never reach logs. That's true for the application, but F-18 shows it's false for Caddy's access log. The threat model also does not cover:
- SSE exhaustion (F-15);
- sign-in hash exhaustion (F-16);
- the reach of the API key (F-20);
- audit bypass by credential holders (F-09).
