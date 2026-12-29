# Runbook: deleting documents and checking the store

All commands run against the Compose stack (`docker compose -p documind ...`). Never run
`docker system prune` or `docker volume prune`: the blob store and the database are volumes.

## Delete one document (a mistake, or a person's request)

1. Find it: the review page's address has the extraction id; `GET /v1/extractions/{id}` gives the
   `document_id`.
2. Delete it, saying who and why (both are kept in the audit's tombstone):

   ```bash
   curl -X DELETE "http://127.0.0.1:8077/v1/documents/<document_id>?by=<your name>&reason=<why>"
   ```

   With an API key configured, add `-H "X-API-Key: <key>"`. Or from the worker container:

   ```bash
   docker compose -p documind exec -T worker python -m documind admin delete <document_id> --by "<your name>" --reason "<why>"
   ```

3. The answer lists what was removed (extractions, review events, files). The document, its
   results, its review history and its files are gone; the audit keeps one line: deleted, the
   file's hash, who, when, why.

## Delete everything older than N days

Set `DOCUMIND_RETENTION_DAYS=N` for the worker (nightly at 03:30), or once by hand:

```bash
docker compose -p documind exec -T worker python -m documind admin purge --older-than 90
```

## Check that the database and the files agree

```bash
docker compose -p documind exec -T worker python -m documind admin fsck
```

`"clean": true` means nothing to do. Otherwise, each problem has a `kind`:

| Kind | Meaning | What to do |
|---|---|---|
| `orphan_blob` | a file no row refers to (a crash, or tables reset by hand) | `fsck --repair` deletes it |
| `stale_temp` | a half-written upload older than an hour | `fsck --repair` deletes it |
| `stuck_extraction` | `running` for 30+ minutes with no live job | `fsck --repair` marks it failed; upload the file again |
| `dangling_events` | review history of an extraction that no longer exists | `fsck --repair` deletes it |
| `missing_blob` | a row whose file is gone | **a person decides**: restore the file from backup, or delete the document |
| `corrupt_blob` | a file whose bytes changed on disk | **a person decides**: restore from backup, or delete the document |

Run `fsck` after any crash, restore, or manual change to the database.
