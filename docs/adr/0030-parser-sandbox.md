# ADR-0030: Files are parsed in a sandbox child process, renders are size-guarded, and jobs are capped at 3 runs

- **Status:** Accepted (your decision, 2026-10-22: "build Stage 2.5 as designed")
- **Date:** 2026-10-22

## Context

- A 637-byte PDF declaring a 6000 pt page took 19 s and 1.9 GB to render; at 14400 pt (legal)
  the process was killed for memory (probe, `docs/SANDBOX_DESIGN.md`).
- In the worker, a killed process leaves its job `doing`; the stalled-job retrier re-queues it
  every minute, forever. A hanging file blocks a worker forever (its heartbeat keeps beating).

## Decision

1. **Size guard** (`pdf/text_layer.render_dpi`): renders stay ≤ 40 MP and ≤ 20,000 px per side by
   lowering the DPI; under 72 DPI, `page_too_large`.
2. **Sandbox** (`documind/sandbox.py`): PDFium and Pillow run in one long-lived child process per
   worker ("spawn", a pipe), replaced every 50 files and after any failure. Time limit 30 s
   (`parse_timeout`), memory growth limit 1.5 GB on Linux (`too_complex`), crash detection
   (`parser_crashed`). All are rejections: not retried.
3. **Job guard** (`jobs/tasks.py`): an extraction started more than `MAX_RUNS = 3` times is
   failed with `too_many_attempts` without being run.
4. **Container cap:** `mem_limit: 4g` and `restart: unless-stopped` on the worker.

The worker, the CLI and the evaluation harness use the sandbox (`--no-sandbox` to skip it);
unit tests parse in-process.

## Consequences

- **E27:** 23 of 23 hostile cases got the right outcome; the worker survived every one and
  processed a clean invoice correctly after each. Largest parser peak 495 MB.
- Starting the child costs about 2.6 s on Windows and 3 s in Docker, once per worker (or per CLI
  run); later files pay about 0.1 s of pickling.
- The memory limit exists only on Linux. The sandbox is a robustness boundary, not a security
  boundary against exploits (no seccomp, same user); that belongs to Phase 6 hardening.
