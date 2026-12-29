# Runbook: backup and restore

DocuMind keeps everything in two Docker volumes: **`documind_pgdata`** (PostgreSQL: documents,
results, reviews, audit, queue) and **`documind_blobs`** (the uploaded files and page images). A
backup is both, taken together. Never run `docker system prune` or `docker volume prune`.

**Verified 2026-10-26** (the database commands in this shell-independent form): they backed up the live stack (21 documents, 0.2 MB dump,
8.2 MB of files), restored it into a scratch database and volume, and `fsck` on the restored copy
was clean with the same counts.

## Back up

From the documind folder, with the stack running (first time: `mkdir backups`):

```bash
docker compose -p documind exec -T db pg_dump -U documind -d documind -Fc -f /tmp/documind.dump
```

```bash
docker compose -p documind cp db:/tmp/documind.dump backups/documind.dump
```

```bash
docker run --rm -v documind_blobs:/data:ro -v "${PWD}/backups:/backup" ubuntu:26.04 tar czf /backup/blobs.tar.gz -C /data .
```

(`${PWD}` works in PowerShell and in bash. The dump is written inside the container and copied
out: in Windows PowerShell 5.1, `pg_dump ... > file` would turn the binary dump into UTF-16 text
and corrupt it.) Take the database first and the files right after: a
file uploaded in between is only an orphan for `fsck` to report, never a missing file. Copy the two
files off the machine; a backup on the same disk is not a backup.

## Restore

1. Stop the API and the worker (the database keeps running):

   ```bash
   docker compose -p documind stop api worker
   ```

2. Restore the database (this replaces it):

   ```bash
   docker compose -p documind exec -T db psql -U documind -d postgres -c "DROP DATABASE documind WITH (FORCE)" -c "CREATE DATABASE documind"
   ```

   ```bash
   docker compose -p documind cp backups/documind.dump db:/tmp/documind.dump
   ```

   ```bash
   docker compose -p documind exec -T db pg_restore -U documind -d documind --no-owner /tmp/documind.dump
   ```

3. Restore the files:

   ```bash
   docker run --rm -v documind_blobs:/data -v "${PWD}/backups:/backup:ro" ubuntu:26.04 sh -c "rm -rf /data/* && tar xzf /backup/blobs.tar.gz -C /data"
   ```

4. Start again and check:

   ```bash
   docker compose -p documind up -d
   ```

   ```bash
   docker compose -p documind exec -T worker python -m documind admin fsck
   ```

   `"clean": true` means the database and the files agree. See
   [deletion-and-fsck.md](deletion-and-fsck.md) for anything it reports.

## Try a restore without touching the live data

Restore into `documind_restore_check` and a volume `documind_restore_blobs`, then run `fsck`
against them with `DOCUMIND_DATABASE_URL=...documind_restore_check` and `DOCUMIND_BLOB_DIR`
pointing at the scratch volume (`docker compose -p documind run --rm --no-deps -e ... -v
documind_restore_blobs:/restored worker python -m documind admin fsck`). Drop both afterwards.
This is how the procedure above was verified.
