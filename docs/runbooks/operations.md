# Runbook: day-to-day operations

## Is it healthy?

```bash
curl http://127.0.0.1:8077/healthz
```

```bash
curl http://127.0.0.1:8077/metrics
```

`/metrics` (Prometheus text) shows documents, extractions by status, the machine's decisions,
review status, the most common review reasons, processing time per reading path, LLM calls, and
the queue by task and status. It holds counts and codes only, never a value from a document.

Logs are JSON lines (`docker compose -p documind logs worker --tail 50`): ids, statuses, codes and
seconds; never a value, a file name, a reviewer's name or a note (redaction test:
`test_logs_never_contain_document_values`). Set `DOCUMIND_LOG_LEVEL=DEBUG` for more.

## Capacity (E29, this laptop)

About **9 documents per minute with 1 worker, 18 with 2** (a mix of text PDFs, scans and photos);
under 0.9 GB per worker. Add a worker for a backlog:
`docker compose -p documind up -d --scale worker=2`. A text PDF takes under a second; scans and
photos 7-30 s each.

## The queue is stuck (documents stay "queued" or "running")

1. Is the worker running? `docker compose -p documind ps`. If it exited, `docker compose -p
   documind up -d`. (A crashed worker restarts by itself; one stopped with `docker stop`/`kill`
   does not.)
2. Look at the queue in `/metrics` (`documind_queue_jobs`): `doing` jobs of a dead worker are put
   back in the queue within about a minute (the `retry_stalled_jobs` task).
3. An extraction `running` for over 30 minutes with no live job: `admin fsck` reports
   `stuck_extraction`, and `admin fsck --repair` marks it failed; upload the file again.
4. An extraction started 3 times is failed with `too_many_attempts` (the file probably crashes the
   worker): look at the file; do not re-queue it blindly.

## After changing a setting (OCR setup, date order, LLM mode, ...)

Stored results were made with the old settings and stay as they are. To read documents again with
the new settings (new extractions, queued; the old ones and their reviews remain as history):

```bash
docker compose -p documind exec -T worker python -m documind admin reprocess
```

Add document ids to reprocess only those. Documents already done with the current settings are
skipped.

## The small LLM (optional)

- Start it: download the model once (`python scripts/fetch_models.py qwen3.5-2b`), then
  `DOCUMIND_LLM_MODE=fill docker compose -p documind --profile llm up -d`.
- It uses about 3 GB of RAM and ~15 s per call, only on documents where the rules left a gap.
- Stop it: `docker compose -p documind stop llm`, and set `DOCUMIND_LLM_MODE=off` (otherwise the
  output records `"llm": {"error": ...}` and the rules decide alone, which is safe).
- Its values never confirm themselves: unless arithmetic confirms them, they go to review.

## Deleting documents

See [deletion-and-fsck.md](deletion-and-fsck.md).
