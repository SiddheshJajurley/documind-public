# Runbooks

| Runbook | When |
|---|---|
| [operations.md](operations.md) | Health, metrics, logs, a stuck queue, reprocessing after a settings change, the LLM service |
| [backup-and-restore.md](backup-and-restore.md) | Backing up the database and files; restoring them (procedure verified 2026-10-26) |
| [production.md](production.md) | **The production stack** (`documind-prod`): first start, users, the certificate, backups, restore drill, upgrades (Stage 6.4) |
| [deletion-and-fsck.md](deletion-and-fsck.md) | Deleting a document or old documents; checking that the database and the files agree |

Development is always `docker compose -p documind`; production is always
`docker compose -p documind-prod -f compose.prod.yaml --env-file var/prod.env`. Never run `docker system prune` or
`docker volume prune`.
