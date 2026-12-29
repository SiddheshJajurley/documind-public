# E29: load test (Stage 4.5)

**Question.** How many documents per minute does the stack handle on this laptop, how long does a
document wait, and how much memory does it need, with 1 and 2 workers?

**Setup** (2026-10-27)
- **Hardware:** Intel Core i5-1335U (10 cores: 2 performance, 8 efficiency; 12 threads), 16 GB RAM,
  Windows 11, Docker Desktop (WSL2), no GPU.
- **Stack:** the default configuration: Tesseract + RapidOCR (weight 2), text-layer trust check,
  parser sandbox, LLM off (its service stopped), 1 worker or 2 (`--scale worker=2`), each worker
  one document at a time.
- **Load:** 200 documents in one burst (uploaded in 8-14 s): 80 text-layer PDFs (40 invoices, 40
  receipts), 60 damaged invoice scans (the bench's four damage types), 60 receipt photos (the
  bench's four scenarios); fresh seeds, a per-run suffix so nothing is deduplicated.
- **Reproduce:** `python experiments/E29-load/run.py --label <name>` against the running stack.
  Reports: `output/report_1-worker.json`, `output/report_2-workers.json`.

## Results

| | 1 worker | **2 workers** |
|---|---|---|
| **Throughput** | **9.2 documents/min** (200 in 21.7 min) | **18.2 documents/min** (200 in 11 min) |
| Waiting + processing, median / 95th percentile | 254 s / 1,245 s | 190 s / 622 s |
| Processing, text-layer PDF (median / p95) | 0.2 / 0.3 s | 0.3 / 0.4 s |
| Processing, damaged scan | 8.7 / 28.6 s | 9.0 / 33.6 s |
| Processing, receipt photo | 9.0 / 13.5 s | 7.0 / 9.7 s |
| Outcomes | 200 succeeded: 72 accepted, 104 review, 24 retake | identical |
| Peak memory: worker(s) | 879 MB | 862 + 816 MB |
| Peak memory: database / API | 110 / 91 MB | 129 / 93 MB |
| Peak CPU (Docker's %, 100 = one thread) | worker 1,462% | workers 1,153% + 1,396% |

- **Two workers double the throughput** (9.2 → 18.2 per minute) with almost no slowdown per
  document: one worker leaves the CPU partly idle between OCR calls (one page at a time, parts of
  the pipeline single-threaded).
- **The same 200 documents get the same 200 decisions** with 1 and 2 workers.
- **Memory is modest:** under 0.9 GB per worker; the whole stack with 2 workers stays under
  2.1 GB (the optional LLM adds about 3 GB).
- **fsck afterwards: clean** (622 documents, 836 files). Page images are shared: the three runs
  rendered identical pages, stored once (214 page images for 623 extractions).
- A text-layer PDF, including the OCR cross-check of its values, takes a fraction of a second; the
  time goes to scans and photos.

## A first run that does not count

The first 1-worker run (2026-10-26, evening) reported 46,757 s: the laptop **went to sleep** in the
middle of one scan, which suspended Docker for 12.5 hours (that scan "took" 44,906 s; the slowest
real one 68 s). Its per-document times were also about twice the clean run's for scans (median
18.8 s against 8.7 s): the machine was slower that evening (probably power or thermal limits). The
clean runs were made with the app keeping the laptop awake.

## Limits

- One laptop; numbers on a server will differ. Throughput with more than 2 workers not measured
  (12 threads: probably close to the limit at 2-3).
- Synthetic documents (one page each). The LLM was off; with it in `fill` mode, documents with
  gaps add about 15 s each and the single LLM server is shared by all workers.
- Burst load only (a backlog); a steady trickle was not measured.
