# Stage 2.5: sandboxed file parsing and the hostile-file corpus (design)

**Status:** built and measured (2026-10-22; ADR-0030, experiment E27). Roadmap exit criterion:
*hostile files fail fast, with the right error codes.* **Met:** 23 of 23 hostile cases got the
right outcome, and the worker survived every one (`experiments/E27-sandbox/README.md`).

## Why: what a bad file can do today (measured)

Probe: each file through `process_bytes` in its own process, inside the app's Docker image,
capped at 3 GB (`var/probe/probe.py`).

| File | Size | Today |
|---|---|---|
| Clean invoice | 1.9 KB | 0.1 s, 82 MB |
| PDF declaring a 3000 pt page | 637 B | 1.5 s, 519 MB |
| PDF declaring a 6000 pt page | 637 B | 19 s, **1.9 GB** |
| PDF declaring a 14400 pt page (largest legal) | 637 B | **killed: out of memory** (exit -9) |
| Blank 3000 pt page (goes to the 300 DPI scan render) | 561 B | 1.2 GB before OCR even starts (then OCR of a 156-megapixel image) |
| 2 million drawing operations | 33 MB | 3.4 s, 808 MB |
| Image "bomb" inside a PDF (30000 x 30000, 0.9 MB) | | fine: PDFium downsamples (118 MB) |
| Recursive form, 100,000-deep nesting, page tree loop | | fine: PDFium guards (or rejects `corrupt_pdf`) |

So the danger is not exotic: **a 637-byte file can take a worker's memory**, because the page
size is never checked before rendering.

And what happens to the **worker** when that occurs (read from `jobs/tasks.py`):
- **A crash loops forever.** The OS kills the worker; its job stays `doing`; the stalled-job
  retrier re-queues it a minute later; the next worker takes it and dies too. `attempts` grows
  but nothing stops on it. One file can take the service down indefinitely (a "poison pill").
- **A hang blocks a worker forever.** The task runs in a thread; the heartbeat keeps beating,
  so a file that renders for an hour never looks stalled.

## The design: four layers, cheapest first

```
                      worker process (OCR, extraction, database)
                                   │  bytes
                                   ▼
 1. size guard     page size read from the PDF header (no rendering):
                   render DPI lowered so the page stays ≤ 40 MP; too big even at 72 DPI → reject
                                   │
 2. sandbox        ┌──────────────── parser child process ────────────────┐
                   │ PDFium: open, count pages, render, extract words     │
                   │ Pillow: decode JPEG / PNG                             │
                   │ limits: memory (RLIMIT_AS, Linux), time (killed by   │
                   │ the parent), recycled every 50 files                  │
                   └──────────────────────────────────────────────────────┘
                                   │  numpy page image + words (pickled through a pipe)
                                   ▼
                   OCR and extraction run on plain arrays in the worker, as today
                                   │
 3. job guard      an extraction already run 3 times is failed (`too_many_attempts`),
                   never run a 4th time: no poison-pill loop, whatever the cause
                                   │
 4. container cap  `mem_limit` on the worker service in compose.yaml: a last backstop
```

### 1. Size guard (`pdf/text_layer.py`)
- PDFium reads the page size from the header without rendering. Before every render:
  `dpi = min(requested, sqrt(MAX_RENDER_PIXELS / page_area_in_square_inches))`, with
  `MAX_RENDER_PIXELS = 40,000,000`, the same limit as photos. An A4 page at 300 DPI is 8.7 MP,
  so normal documents never change.
- Below 72 DPI the text would be unreadable anyway: reject `page_too_large`.
- Cheap and in-process, so it also protects the CLI and the evaluation harness.

### 2. Sandbox (`documind/sandbox.py`, new)
- **What runs inside:** only the code that parses untrusted bytes, PDFium and Pillow (both C
  libraries with a history of security bugs). OCR, extraction, the database and the review
  image stay in the worker: they only ever see numpy arrays.
- **One long-lived child per worker,** started with `spawn`, talking through a `Pipe`. Starting
  a process per file would add 1-2 s (numpy, PDFium imports); reusing it costs nothing. It is
  replaced after 50 files (memory fragmentation, leaks) and after any failure.
- **Limits:**
  - *Time:* the parent waits at most `PARSE_TIMEOUT` (30 s; a clean page takes 0.1-0.5 s). On
    timeout it kills the child: `parse_timeout`.
  - *Memory:* on Linux (the Docker worker) the child sets `RLIMIT_AS` to 1.5 GB at start, so an
    over-allocation is a `MemoryError` inside the child (`too_complex`), not the OS killing the
    worker. On Windows there is no `RLIMIT_AS`: the time limit and size guard still apply.
  - *Crash:* if the child dies (segfault, kill), the parent sees the pipe close:
    `parser_crashed`, with the exit code. The child is restarted for the next file.
- **Error codes** (all `InputRejected`, so the job is `rejected` and **not** retried; the same
  file would fail the same way): `parse_timeout`, `parser_crashed`, `too_complex`,
  `page_too_large`, plus the existing `corrupt_pdf`, `encrypted_pdf`, `unsupported_page`,
  `image_too_large`, `corrupt_image`, `unsupported_format`.
- **Same results:** the child returns exactly what `read_pdf_page` and `decode_image` return
  today; bench-v0 must give identical numbers.
- **Who uses it:** `process_bytes(..., sandbox=...)`. The worker and CLI use a sandbox by default;
  unit tests pass an in-process "sandbox" (no child) so they stay fast, and dedicated tests use
  the real one.

### 3. Job guard (`jobs/tasks.py`)
- `start_attempt` already counts runs. If an extraction has already been started
  `MAX_RUNS = 3` times, the job marks it `failed` with `too_many_attempts` and returns, without
  touching the file. This ends the poison-pill loop even for a crash the sandbox does not cover
  (for example inside ONNX Runtime during OCR).

### 4. Container memory cap (`compose.yaml`)
- `mem_limit: 4g` on the worker, so even a bug in the worker cannot take the laptop's memory.
  With layer 3, a container killed for memory restarts and the file is failed after 3 runs.

## The hostile-file corpus (`synth/hostile_files.py`) and experiment E27

About 20 generated files, each with the outcome it **must** have:

| Group | Files | Expected |
|---|---|---|
| Size | 6000 pt and 14400 pt pages; blank 3000 pt page (scan path); 1x50000 pt sliver | processed at a lowered DPI, or `page_too_large`; never > 1.5 GB |
| Decompression | image bomb inside a PDF; PNG declaring 100 MP; JPEG declaring 60000 x 60000 | fine (downsampled), `image_too_large`, `image_too_large` |
| Structure | page-tree loop; recursive form; 100,000-deep nesting; xref pointing past the end; zero pages | `corrupt_pdf` or a normal result, never a crash |
| Lies | PDF signature + JPEG body; PNG with a PDF header inside; truncated JPEG / PNG / PDF; encrypted PDF | the right `corrupt_*` / `encrypted_pdf` code |
| Cost | 2 million drawing operations | finishes under the time limit, or `parse_timeout` |
| Crash and hang (test hooks, tests only) | a child that segfaults; a child that sleeps 60 s | `parser_crashed`; `parse_timeout` in 30 s |

**E27 measures**, for each file: outcome code, seconds, the child's peak memory; and after every
hostile file, that the **next clean invoice is still processed correctly** (the worker
survives). Plus: bench-v0 dev unchanged, and the time the sandbox adds per document.

**Live test on the Docker stack:** upload the 14400 pt PDF and a clean invoice; the first is
`rejected` (`page_too_large` or `too_complex`), the second `succeeded`, and the worker container
never restarts.

## What it costs

- About 10-30 ms per file for pickling the page image through the pipe (3.9 MB at 200 DPI);
  a child restart (about 1.5 s) only every 50 files or after a failure.
- No new dependencies (standard `multiprocessing` and `resource`).

## Not in this stage

- **OCR engines in the sandbox:** Tesseract already runs in its own container; RapidOCR (ONNX)
  runs in the worker on decoded arrays, not on untrusted file bytes, and layer 3 covers a crash.
- Multi-page PDFs (still page 1 only), seccomp or network isolation of the child (Phase 6
  deployment hardening), virus scanning.
