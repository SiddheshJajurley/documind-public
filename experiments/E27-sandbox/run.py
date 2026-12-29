"""E27: do hostile files fail fast, with the right codes, and does the worker survive them?
Design: docs/SANDBOX_DESIGN.md (Stage 2.5).

Run inside the app image, where the worker runs (Linux: the memory limit applies), capped like
the worker (4 GB):

    docker run --rm --memory 4g --memory-swap 4g -v <repo>:/work -e PYTHONPATH=/work/src
        --entrypoint python documind/app:dev /work/experiments/E27-sandbox/run.py

For each file of `synth.hostile_files` and each sandbox test hook, in its own worker-like
process: the full pipeline (`process_bytes`, default OCR) with a `Sandbox`, then a clean invoice
through the *same* sandbox and OCR engine (does the worker survive?). Recorded: the outcome, the
time, the parser child's peak memory and the worker process's peak memory.
"""

from __future__ import annotations

import datetime as dt
import json
import multiprocessing as mp
import resource
import time
from pathlib import Path

from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import InputRejected, LazyEngine, process_bytes
from documind.sandbox import ParseRejected, Sandbox
from documind.synth.hostile_files import HOSTILE_FILES
from documind.synth.invoice import make_invoice

OUT = Path(__file__).resolve().parent / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
HOOKS = {  # name: (operation, argument, allowed outcomes)
    "hook_hang_60s": ("_test_sleep", 60, {"parse_timeout"}),
    "hook_crash": ("_test_exit", 139, {"parser_crashed"}),
    "hook_allocate_4gb": ("_test_allocate", 4096, {"too_complex"}),
}
OUTER_LIMIT = 300  # seconds per case, a safety net for the experiment itself


def case(name: str, q) -> None:
    engine, sandbox = LazyEngine(), Sandbox()
    started = time.perf_counter()
    try:
        if name in HOOKS:
            op, arg, _ = HOOKS[name]
            sandbox._call(op, arg)
            outcome = "ok"
        else:
            hostile = next(h for h in HOSTILE_FILES if h.name == name)
            result = process_bytes(hostile.make(), SETTINGS, engine, sandbox=sandbox)
            outcome = "ok"
            detail = f"{result.path}, {result.extraction.decision.action}"
    except (InputRejected, ParseRejected) as e:
        outcome, detail = e.code, str(e)[:120]
    except Exception as e:  # noqa: BLE001 - a wrong outcome, recorded
        outcome, detail = f"error:{type(e).__name__}", str(e)[:120]
    seconds = time.perf_counter() - started
    child_peak = sandbox.last_peak_mb
    # Does the same worker (sandbox + OCR engine) still process a clean invoice correctly?
    invoice = make_invoice(1)
    after = process_bytes(invoice.pdf, SETTINGS, engine, sandbox=sandbox)
    clean_ok = after.extraction.decision.action == "accept" and str(
        after.extraction.fields["total"].value
    ) == invoice.key_values["total"].replace(",", "")
    sandbox.close()
    engine.close()
    q.put(
        {
            "outcome": outcome,
            "detail": locals().get("detail", ""),
            "seconds": round(seconds, 2),
            "parser_peak_mb": child_peak,
            "worker_peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            "clean_invoice_after": clean_ok,
        }
    )


def main() -> None:
    OUT.mkdir(exist_ok=True)
    rows = []
    cases = [(h.name, h.group, set(h.allowed)) for h in HOSTILE_FILES] + [
        (name, "sandbox_hook", allowed) for name, (_, _, allowed) in HOOKS.items()
    ]
    ctx = mp.get_context("spawn")
    for name, group, allowed in cases:
        q = ctx.Queue()
        p = ctx.Process(target=case, args=(name, q))
        p.start()
        p.join(OUTER_LIMIT)
        if p.is_alive():
            p.kill()
            p.join()
            row = {"outcome": "WORKER HUNG", "clean_invoice_after": False}
        elif p.exitcode != 0:
            row = {"outcome": f"WORKER DIED (exit {p.exitcode})", "clean_invoice_after": False}
        else:
            row = q.get()
        row = {"name": name, "group": group, "allowed": sorted(allowed), **row}
        row["correct"] = row["outcome"] in allowed
        rows.append(row)
        print(json.dumps(row), flush=True)
    summary = {
        "cases": len(rows),
        "correct_outcome": sum(r["correct"] for r in rows),
        "worker_survived_and_clean_invoice_ok": sum(r["clean_invoice_after"] for r in rows),
        "max_parser_peak_mb": max((r.get("parser_peak_mb") or 0) for r in rows),
        "max_worker_peak_mb": max((r.get("worker_peak_mb") or 0) for r in rows),
        "slowest": max(rows, key=lambda r: r.get("seconds", 0))["name"],
    }
    print(json.dumps(summary))
    (OUT / "report.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
