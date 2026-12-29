# ADR-0002: Python 3.12, uv, `src` layout, CPU-first with optional GPU extras

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

- Development happens on a laptop with **no NVIDIA GPU** (i5-1335U, 15.6 GB RAM, Python 3.12.10).
  GPU work happens on a separate RTX 4060 laptop.
- This laptop blocks generated `.venv\Scripts\*.exe` launchers, while `python -m <tool>` works.
- MiniRewrite already uses uv with separate `cpu` and `cuda` torch extras on these machines.

## Alternatives

| Option | For | Against |
|---|---|---|
| **uv + `pyproject.toml` + committed `uv.lock`; torch through `cpu`/`cuda` extras; heavy engines as optional extras** | Same tool and pattern as MiniRewrite; reproducible on both machines; light default install | Must remember the extras; the uv learning curve is already paid |
| conda | Handles non-Python CUDA libraries | A second ecosystem; slower; different lockfile story |
| pip + `requirements.txt` | Familiar | No lock of transitive dependencies across platforms without extra tools |

## Decision

- Python 3.12 and uv, with a committed lockfile.
- The `src/documind` layout.
- torch only through `cpu` or `cuda` extras, routed to PyTorch's own indexes, as uv's PyTorch guide
  shows.
- OCR, layout and LLM engines as optional extras: `ocr-rapid`, `ocr-doctr`, `docling`, `llm`.
- **The default install must run the whole basic pipeline on CPU.**
- Every documented command uses `python -m …` (for example `python -m pytest`,
  `python -m uvicorn`, `python -m alembic`), because launchers are blocked on this laptop.

## Rationale

- The CPU-first rule follows from the hardware. A design whose default path needs a GPU cannot be
  developed on the machine you develop on.
- Optional extras keep heavy and conflicting dependencies out of the core. For example, docTR
  needs `opencv-python` and RapidOCR needs `opencv-python-headless`, and both provide `cv2`
  [OCR-8, OCR-9].

## Consequences

- Each extra gets its own CI job running the conformance suite.
- Some extras may never be installable together; that is acceptable.

## Verified facts relied on

INF-19 (uv: dependency groups, PyTorch index routing), OCR-8, OCR-9, IMG-1.

## Reconsider when

- A required engine needs non-Python CUDA libraries that pip wheels cannot provide.
- Or Python 3.12 loses support in a core dependency. Note that pikepdf, PyMuPDF and Pillow 13
  already require Python 3.11 or later [PDF-4, PDF-1, IMG-2].

## Validating experiment

Phase 1.1: `uv sync --extra cpu` followed by `python -m pytest` on a clean clone on this laptop.
