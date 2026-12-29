# E12: the job-queue spike (kill the worker mid-job)

**Question (ADR-0010).** Does Procrastinate on PostgreSQL lose or duplicate work when a worker
dies mid-job? Does a CPU-bound task stall the worker's heartbeat? Does the queueing lock refuse
a duplicate? This is also stage 1.6's exit test: "upload → job → JSON over HTTP; the
kill-the-worker test passes".

**Setup** (2026-10-22)
- **Stack:** the Compose stack (`docs/STAGE_1_6_DESIGN.md`): PostgreSQL 18, API, 2 workers
  (concurrency 1 each, heartbeat every 5 s, stalled after 30 s). It runs on this CPU-only
  laptop, in Docker.
- **Load:** 50 bench-v0 dev documents uploaded over HTTP (20 text PDFs, 15 scans, 15 photos,
  interleaved): jobs from 0.05 s to about 10 s.
- **The kill:** `docker kill` (SIGKILL, no clean shutdown) on worker 1 as soon as a Tesseract
  process runs inside it. It stays dead; worker 2 finishes the work.
- **Reproduce:** `python experiments/E12-queue-spike/run.py`. It resets only the `documind`
  project's tables and queue; the other project's containers are never touched.

## Results

| Check | Run 1 | Run 2 (retrier prioritized) |
|---|---|---|
| Extractions finished | **50/50 succeeded** | **50/50 succeeded** |
| Lost (still queued/running, or missing) | **0** | **0** |
| Extractions with more than one queue job | **0** | **0** |
| Job killed mid-OCR, run again (attempts = 2), one result | yes (a scan) | yes (a photo) |
| Kill → re-run started | **138 s** | **34 s** |
| Longest heartbeat gap of the live worker during OCR | 4.1 s | 5.0 s (interval 5 s) |
| Second job with the same queueing lock | refused | refused |
| Same file uploaded again | same extraction, `deduplicated` | same |
| Field micro F1 vs gold (same in both runs) | 0.952 | 0.952 |
| Wall time | 153 s | 144 s |

## What we learned

1. **Nothing was lost and nothing was duplicated.** The killed job ran again and overwrote its
   own extraction row: one result, `attempts = 2`. At-least-once delivery plus an idempotent
   write gives an exactly-once *result*.
2. **The re-queue is ours, not Procrastinate's.** A killed worker's job stays `doing` forever
   unless something retries it, which matches its 3.10 source. Our periodic `retry_stalled_jobs`
   did it.
3. **Run 1 exposed a queueing bug in our design.** The retrier sat in the same queue as the
   extraction jobs, behind about 40 of them, so the dead worker's job waited 138 s. With
   priority 100 it runs as soon as the current job ends: 34 s, which is the 30 s "no heartbeat"
   threshold plus the rest of the current job.
4. **CPU-bound sync tasks do not stall the heartbeat.** Procrastinate runs sync tasks in a
   thread, and OpenCV, NumPy and the Tesseract subprocess release the GIL. The live worker's
   heartbeat never went more than its 5 s interval without updating.
5. **ADR-0010 holds.** Procrastinate stays; the hand-written `SKIP LOCKED` fallback is not
   needed.

## Limits

- One kill per run, 2 workers, 50 jobs. Not tested: killing the database, a network partition
  between worker and database, or a worker frozen without dying (it would keep its heartbeat
  and hold its job; a job time limit would be needed for that).
- The 34 s re-queue delay is set by `STALLED_AFTER = 30 s`. Lower it for faster recovery, at the
  risk of re-queueing a job whose worker is only slow to send its heartbeat.
