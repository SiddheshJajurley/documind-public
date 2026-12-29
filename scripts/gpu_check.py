"""Phase 5.1 (E13): is the GPU ready for training? Writes var/gpu_check.json.

    python scripts/gpu_check.py            # exit 1 when there is no usable CUDA GPU
    python scripts/gpu_check.py --cpu-ok   # the CPU smoke test: report, exit 0 anyway

Checks: torch and transformers import; CUDA available; the device's name, memory and compute
capability; bf16 support; a real matrix multiplication on the GPU, compared with the CPU result;
how much memory is free. Docs: docs/PHASE5_KIT.md.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "var" / "gpu_check.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpu-ok", action="store_true", help="do not fail without a GPU")
    args = parser.parse_args()
    report: dict = {"python": platform.python_version(), "platform": platform.platform()}
    try:
        import torch
        import transformers
    except ImportError as e:
        print(f"missing: {e.name}. Run: uv sync --extra train --extra cu128", file=sys.stderr)
        return 1
    report |= {
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "cuda_build": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
    }
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        free, total = torch.cuda.mem_get_info(0)
        a = torch.randn(2048, 2048)
        b = torch.randn(2048, 2048)
        expected = a @ b
        start = time.perf_counter()
        got = (a.cuda() @ b.cuda()).cpu()
        torch.cuda.synchronize()
        report |= {
            "device": props.name,
            "compute_capability": f"{props.major}.{props.minor}",
            "memory_total_gb": round(total / 1e9, 2),
            "memory_free_gb": round(free / 1e9, 2),
            "bf16": torch.cuda.is_bf16_supported(),
            "matmul_ok": bool(torch.allclose(got, expected, rtol=1e-3, atol=1e-2)),
            "matmul_seconds": round(time.perf_counter() - start, 3),
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    ready = report["cuda_available"] and report.get("matmul_ok", False)
    if not ready:
        print("no usable CUDA GPU" + (" (accepted: --cpu-ok)" if args.cpu_ok else ""))
    return 0 if ready or args.cpu_ok else 1


if __name__ == "__main__":
    sys.exit(main())
