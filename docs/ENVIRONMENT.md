# Environment and Phase 0 results

All numbers below were **measured on 2026-10-21 on the development laptop**. Nothing here is
estimated. The training laptop has not been checked yet.

## Development laptop

| Item | Result | Effect on the plan |
|---|---|---|
| OS | Windows 11 Business, 10.0.26300, 64-bit | — |
| CPU / RAM / GPU | i5-1335U; 15.6 GB RAM; no NVIDIA GPU | The CPU-first design (ADR-0002) stands |
| Disk | 329.8 GB free on C: | — |
| Python / uv / git | Python 3.12.10; uv 0.13.4 (full path, not on PATH in older shells); git 2.55.0 | As planned |
| **WSL2** | Default version 2. Distros: `Ubuntu` (Ubuntu 26.04 LTS, kernel 6.18, Python 3.14.4) and `docker-desktop`. | **Assumption A-1 holds** |
| WSL2 memory | 7,758 MiB visible inside Ubuntu; Docker reports 8,135,512,064 bytes (7.58 GiB) | Matches the documented default of 50% of Windows RAM (INF-18). Risk R13 is real; keep the default for now (M-11). |
| **Docker** | Docker Desktop 29.7.2; `docker run --rm hello-world` succeeded; image pulls from Docker Hub work | **Assumption A-2 holds.** The PostgreSQL decision (ADR-0009) needs no fallback. |
| Tesseract | Not installed on Windows or in WSL Ubuntu. Tesseract 5.5.0 runs fine in a throwaway `ubuntu:26.04` container. | Assumption A-4 (a native Windows install) is untested. Running OCR in Docker or WSL works today. |
| PostgreSQL | Not installed natively | Run it in Docker Compose, as planned |
| `VirtualizationFirmwareEnabled` | Reports `False` | Normal when Hyper-V is already running. WSL2 and Docker both work, so this is not a problem. |

Side effects on the system: Docker pulled the `hello-world` and `ubuntu:26.04` images. Every
container was started with `--rm`, so none remain. Nothing was installed on Windows or in WSL.

**Containers from another project are already running** (not touched):
- `other_postgres` on host port 5433.
- `other_catalog_db` on host port 5442.
- A Redis container, stopped.

DocuMind's Compose file must therefore use its own project name and volumes, and a free host port
for PostgreSQL: 5432 is free today; 5433 and 5442 are taken. It must not reuse their containers.
The two running databases also use part of the 7.58 GiB Docker memory budget (risk R13).

## Feasibility spike: experiment E00 and the PDF decision, run early

A throwaway script (kept outside this repository, in the session scratch folder) tested the two
decisions everything else depends on: ADR-0004 (pypdfium2) and ADR-0003 (the coordinate
convention).

What it did:

1. Built a one-page digital invoice PDF with 53 known words.
2. Read it with pypdfium2 5.14.0.
3. Rendered it at 200 DPI.
4. Simulated a bad scan: rotated 93° (a page fed sideways plus 3° of skew), scaled to 0.9, with
   added noise. Saved it as an image-only PDF.
5. Corrected the 90° part, estimated the skew with a projection-profile search, and deskewed.
6. Ran Tesseract 5.5.0 (in Docker) on the clean page and on the corrected scan.
7. Mapped the scan's OCR boxes back to the upright page and compared them.

The fictional invoice matches the walkthrough in proposal section F.

| Check | Result | Threshold in the proposal | Verdict |
|---|---|---|---|
| Text layer: words found | 53 / 53, no extras; 344 characters; every box inside the unit square | — | Pass |
| Page routing | Digital PDF → `text_layer`; the image-only scan PDF → `ocr` | — | Pass |
| Render time, 200 DPI, one page | 0.10 s (1653 × 2339 px) | — | — |
| **Coordinate convention against real ink** | 53 / 53 boxes land on ink. **With the classic bug (forgetting PDF's y-axis points up): 0 / 53.** The check catches the bug. | — | Pass |
| Boxes mapped forward into the warped scan land on ink | 53 / 53 | — | Pass |
| **E00(a)** polygon round trip (forward, then inverse) | Minimum IoU 1.000 | ≥ 0.99 | Pass |
| E00(a) variant: storing only an axis-aligned box in the skewed scan, then mapping back | **Median IoU 0.719** | — | **Confirms that the IR must keep polygons** (ADR-0003), not just boxes |
| Orientation detection (Tesseract OSD) on the sideways scan | "Rotate: 270", confidence 9.84: the correct fix | — | Pass |
| Deskew estimate (projection profile, ¼ resolution, 0.1° steps) | −3.2° against a true −3.0°; 0.96 s | — | Pass (0.2° error) |
| OCR on the clean render vs text-layer boxes | 53 / 53 words, all exact; median IoU 0.953 (min 0.591) | — | Pass |
| OCR on the corrected scan, mapped back, vs text-layer boxes | 51 / 53 words; median IoU 0.942 (min 0.900) | — | Pass |
| **E00(b)** OCR on scan mapped back vs OCR on clean render | 51 / 53 matched; **median IoU 0.955** (min 0.620) | median ≥ 0.8 | **Pass** |
| Key values read exactly on the scan | `INV-2026-0042`, `03/04/2026`, `03/05/2026`, `180.00`, `1,200.00`, `1,476.00`: all exact; mean word confidence 95.7 | — | Pass |
| **OCR errors on the scan** | **Two tokens dropped, none misread:** the single-digit quantities `2` and `3` in the line-item table | — | A real failure mode (below) |
| Tesseract time per page (in Docker on WSL2, this CPU) | 0.67 s clean; 1.13 s scan | E01 budget suggestion: ≤ 10 s | Comfortably within it |
| Hostile inputs | A truncated PDF and a PNG renamed `.pdf` both raise `PdfiumError` ("Data format error"); the PNG also fails the `%PDF-` signature check | — | Pass: rejected cleanly, no crash |

**What this means:**

- The coordinate convention, pypdfium2 and Tesseract-in-Docker work on this laptop. The proposal's
  direction holds for the riskiest decision (top-5 risk #1). A CPU-only OCR baseline is also
  plausible (risk #2), though one synthetic page is far from the 30-page E01 bake-off.
- **The dropped single-digit quantities are exactly the kind of error the design must catch.**
  - With `quantity` missing, rule R-ARITH-003 (quantity × unit price = amount) cannot be
    evaluated, so the document goes to review instead of being accepted silently.
  - E01 should test whether a different page-segmentation mode or upscaling recovers isolated
    short tokens in table cells.
- **Limits of this spike:**
  - One synthetic page with a clean font. That is not evidence about real scans, receipts or
    other engines.
  - Orientation was detected by Tesseract but *applied* from the known value.
  - The deskew search ran on one image.

## Still to check

- **Training laptop:** OS, NVIDIA driver, `nvidia-smi` on Windows and inside WSL2, Docker GPU
  support (E13), Python version.
- **Native Tesseract on Windows** (A-4): only needed if OCR should run outside Docker or WSL.

## OCR speed on this laptop (measured 2026-10-21)

| Cost | Seconds |
|---|---|
| `docker run --rm` per Tesseract call (a new container each time) | 0.70–0.88 |
| `docker exec` into a kept-running container (`TesseractEngine(persistent=True)`) | 0.29–0.35 |
| One full-page pass, 200 DPI invoice | about 0.5–1.6 (E15) |
| The same page enlarged 2× | about 1.4–2.4 (E15) |
| The contrast + threshold view on a noisy JPEG page | about 23, while reading almost nothing; now never used on noisy pages |

**What makes a photo slow:** about six OCR calls per photo (orientation, two to four views,
two recovery passes), the 4× pixel count of enlarged views, and processing photos one at a
time.

**What is in place:**
- the persistent container;
- photos processed in parallel (E16 uses 4 workers, each Tesseract limited to 2 threads via
  `OMP_THREAD_LIMIT`; the laptop has 12 logical CPUs);
- views planned from measured quality, so clean pages need 2 passes.

**Next:**
- re-read only uncertain regions instead of whole enlarged pages;
- a native Tesseract (in WSL, or inside the app's own container) removes the per-call
  container cost entirely.

The Docker image `documind/tesseract:5.5` (Ubuntu 26.04, Tesseract 5.5.0, `eng` + `osd`) is
built from `docker/tesseract.Dockerfile`.
