# ADR-0022: Docker Compose for local development; GPU through Docker Desktop on WSL2, later

- **Status:** Proposed (depends on assumptions A-1 to A-3). Two parts are accepted:
  - WSL2 keeps its default memory limit until a measured run shows memory pressure (decision
    M-11, approved 2026-10-21).
  - **Only fine-tuning requires the RTX 4060 laptop. Everything else must run on any device,
    CPU-only included** (your statement, 2026-10-22). This confirms the CPU-first design
    (ADR-0002): inference, OCR, extraction, validation and the tests never need a GPU.
  The rest of this record is still open for review.
- **Date:** 2026-10-21

## Context

- From Phase 1.6 we run PostgreSQL, the API and the worker together.
- GPU inference and training happen only on the training laptop (Phase 5).
- The spec lists WSL2 Ubuntu and Docker, but **neither has been verified on either machine**.
- This laptop's security policy already blocks some executables.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Compose with three services (`db`, `api`, `worker`, one image for both app services); optional profiles `llm` (Ollama) and `gpu`** | One command starts everything; production-like; a clean Linux environment for Tesseract and libraries | Requires Docker; WSL2's default memory is 50% of Windows RAM [INF-18] |
| Native Windows processes plus a native PostgreSQL | No Docker | Tesseract and other dependencies differ by OS; less reproducible |
| Everything inside WSL2 without Docker | Linux environment; native GPU (CUDA on WSL) [INF-17] | Manual service management |

**For the GPU:**
- Docker Desktop documents GPU support with the WSL2 backend and NVIDIA drivers [INF-15].
- NVIDIA's CUDA-on-WSL guide lists Docker support, and warns against installing a Linux display
  driver inside WSL [INF-17].
- The NVIDIA Container Toolkit's own install pages do not mention WSL [INF-16].

## Decision

- Compose for local development from Phase 1.6. Commands inside containers use `python -m …`.
- For the GPU (Phase 5), prefer **Docker Desktop's documented WSL2 GPU path**. Fall back to native
  CUDA inside WSL2 without Docker.
- Record the actual setup in `docs/ENVIRONMENT.md` after E13.

## Rationale

Use the documented, supported path first. Native WSL2 CUDA is the fallback because NVIDIA documents
it directly.

## Consequences

- WSL2 memory is shared by every container. Measure peak RSS before raising `.wslconfig` limits
  (decision M-11).
- CUDA on WSL limits pinned and unified memory [INF-17]. For example, PyTorch `DataLoader(pin_memory=True)`
  may behave differently than on native Linux; E13 checks it.

## Verified facts relied on

INF-15, INF-16, INF-17, INF-18.

## Reconsider when

- Phase 0 shows Docker is unavailable on the development laptop: use native PostgreSQL plus
  processes (ADR-0009's fallback).
- Or the GPU path fails in E13.

## Validating experiment

- **Phase 0:** `docker run --rm hello-world` on both machines.
- **E13** on the training laptop:
  - Docker Desktop's GPU check: `docker run --rm -it --gpus=all nvcr.io/nvidia/k8s/cuda-sample:nbody nbody -gpu -benchmark` [INF-15].
  - A PyTorch CUDA tensor operation, run in a container and natively in WSL2.
