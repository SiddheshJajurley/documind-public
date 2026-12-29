# Runbook: DocuMind in production on this laptop

Stage 6.4, docs/DEPLOYMENT_DESIGN.md, ADR-0042. The production stack is the Compose project
**`documind-prod`** (file `compose.prod.yaml`); development stays `documind`. Never use another
project name, and never touch other projects' containers (ports 5433 and 5442).

All commands run from the repository root, in **PowerShell**. A shortcut for this session:

```powershell
function prod { docker compose -p documind-prod -f compose.prod.yaml --env-file var/prod.env @args }
```

## The short way

`python -m documind start` does steps 1 to 3 below (and `--build` upgrades, after a backup);
`python -m documind doctor` checks everything and names the fix (ADR-0077). Step 4, the
certificate, stays yours. A new installation starts without the LLM; one made before 2026-12-22
keeps it until `start --lite`.

What reviews have taught so far, and the approved documents as test data (they hold real
values: keep them under `var/`, never in git):

```powershell
prod exec api python -m documind admin learning-report
prod exec api python -m documind admin export-benchmark --out /tmp/bench   # then: prod cp
```

## First start

1. Create the secrets (once; refuses to overwrite):
   ```powershell
   .venv\Scripts\python.exe scripts/init_prod.py
   ```
   `var/prod.env` holds the database password, the program API key and the backup time zone.
   Keep it private. Losing it locks you out of the database volume.
2. Start (the LLM model must be in `var/models`: `scripts/fetch_models.py qwen3.5-2b`):
   ```powershell
   prod up -d --build
   ```
3. Create your own admin account (the password is asked for twice, not shown):
   ```powershell
   prod exec api python -m documind admin user add YOURNAME --role admin
   ```
4. Trust Caddy's local certificate, so the browser shows no warning. Copy it out, then add it to
   **your user's** trusted roots (no administrator rights needed):
   ```powershell
   docker cp documind-prod-caddy-1:/data/caddy/pki/authorities/local/root.crt var/caddy-root.crt
   Import-Certificate -FilePath var\caddy-root.crt -CertStoreLocation Cert:\CurrentUser\Root
   ```
   Windows asks you to confirm. Edge and Chrome use this store; Firefox has its own setting.
5. Open **https://documind.localhost:8443** and sign in.

## Users

```powershell
prod exec api python -m documind admin user add NAME --role reviewer   # or --role admin
prod exec api python -m documind admin user passwd NAME   # new password; ends their sessions
prod exec api python -m documind admin user disable NAME  # cannot sign in; sessions end now
prod exec api python -m documind admin user enable NAME
prod exec api python -m documind admin user list
```

- Passwords: at least 12 characters. 5 wrong in a row lock the account for 15 minutes.
- Sessions end after 30 minutes idle or 12 hours.
- Reviewers upload, read, correct, approve and reject. Admins can also delete documents.
- **The verification accounts** `admin-test` and `reviewer-test` were made by
  `scripts/verify_prod.py`'s setup, with passwords in `var/prod-test-accounts.env`. Disable them
  once your own admin works:
  `prod exec api python -m documind admin user disable admin-test`, and the same for
  `reviewer-test`.

## Programs (API key)

The key in `var/prod.env` (`DOCUMIND_API_KEY`) may **upload and read only**, sent as
`X-API-Key`. Reviewing always needs a person signed in.

## Backups

- **Every day at 02:30 local time**, the `backup` service writes
  `var/backups/daily-<time>/` (or `weekly-` on Sundays). Each holds `documind.dump`, the database
  checked readable with `pg_restore --list`, and `blobs.tar.gz`, the stored files.
- **If the laptop sleeps through 02:30**, the backup runs within a minute of waking (the job
  reads the wall clock every minute and backs up whenever the last success is older than the
  most recent 02:30). Before 2026-11-14 it slept for hours at a time, and backups ran only every
  3-4 days. A failed attempt is retried after 15 minutes.
- It keeps 7 daily and 4 weekly backups. `var/backups/LAST_OK` records the last success. The
  service shows as **unhealthy** in `prod ps` when a backup failed (`LAST_ERROR`) or the last
  success is more than 26 hours old (`sh /backup.sh health`); `scripts/verify_prod.py` checks the
  same.
- A backup now: `prod exec backup sh /backup.sh once`.
- **Restore drill (monthly):** `.venv\Scripts\python.exe scripts/restore_drill.py` restores the
  newest backup into a scratch database, compares the row counts with the live ones, checks that
  every file the restored database refers to is in `blobs.tar.gz` with the right content, drops
  the scratch database, and prints how long each part took. The live data is not touched.
  First run (2026-11-14): database restored in 5.3 s, 15 s in all, but production held no
  documents then, so that time is not a real recovery time.
- The dump is taken before the files archive, so a backup is not one atomic snapshot: a document
  deleted in between leaves a row whose file the archive lacks; the drill reports it.
- The backups are on this laptop's disk. Copy `var/backups` elsewhere (a USB drive) if the laptop
  itself must not be a single point of loss.

## Restore for real (after a disaster)

Use the procedure in [backup-and-restore.md](backup-and-restore.md) with `prod` in place of
`docker compose -p documind`: stop `api` and `worker`, restore the dump into the `documind`
database, untar `blobs.tar.gz` into the blobs volume, then start them and run
`prod exec api python -m documind admin fsck`.

## Health and checks

```powershell
prod ps                                     # all "Up"; db, api, llm, backup "healthy"
prod logs --tail 50 worker                  # JSON lines, no document content
.venv\Scripts\python.exe scripts/verify_prod.py   # 18 checks over HTTPS (uploads and deletes one test invoice)
```

## Security check (monthly, and after any dependency change)

```powershell
.venv\Scripts\python.exe scripts/security_check.py
```
It checks known vulnerabilities (pip-audit, and Trivy on the image), licences (ADR-0019), the model
files against `models.lock.json`, and that every image is pinned. It regenerates the SBOMs in
`sbom/` and writes `security/report.json`. A failure is fixed (upgrade, rebuild, tests) or
recorded in `security/accepted.toml` with a reason and an expiry date. Ubuntu fixes arrive by
rebuilding the image: `prod build --pull` and `prod up -d`. The threat model is
`docs/THREAT_MODEL.md`.

**BitLocker:** the database, files and backups are only as safe as this disk. Check, as
administrator: `manage-bde -status C:` ("Protection On").

## Upgrades

1. Take a backup (`prod exec backup sh /backup.sh once`).
2. `prod up -d --build`. The `migrate` service applies database migrations before the API starts.
3. Run `scripts/verify_prod.py`.

**How this laptop is upgraded** (since 2026-12-22). The main checkout holds older, uncommitted
work, so production never runs from it: `start`, `up` or `--build` there would bring old settings back.

1. Wait for CI on the exact commit. Take a backup.
2. Export the commit with `git archive` into `var/release/<commit>` and copy `prod.sh` and
   `compose.here.yaml` from the previous release (they point at this laptop's `var/`).
3. Build `documind/app:<commit>` there and scan it. Tag the running image `rollback-<date>`.
4. Tag the new image `documind/app:0.1.0`, then `sh prod.sh up -d --no-build` in the new folder.
5. Run `verify_prod.py`, `security_check.py` and `doctor`.

To go back: tag the rollback image `documind/app:0.1.0` and run `sh prod.sh up -d --no-build` in
the previous release's folder. If the upgrade migrated the database, restore the backup too. Keep
the live release folder: its Caddyfile and backup script are mounted from it.

## Stop

`prod down` stops it and keeps every volume. **Never** add `-v`: that deletes the database and the
files. `docker system prune` and `docker volume prune` are never used here.
