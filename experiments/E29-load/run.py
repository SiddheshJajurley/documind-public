"""E29: load test on the running stack (Stage 4.5, docs/PHASE4_DESIGN.md).

    python experiments/E29-load/run.py --label 1-worker
    (docker compose -p documind up -d --scale worker=2)
    python experiments/E29-load/run.py --label 2-workers

200 documents in one burst, the way a backlog arrives: 80 text-layer PDFs (40 invoices, 40
receipts), 60 damaged invoice scans (the bench's four damage types), 60 receipt photos (the
bench's four photo scenarios). Fresh seeds (7000+), and a per-run suffix after the end of each file
so a second run is not deduplicated. Measured:
- **throughput:** documents per minute from the first upload to the last finished;
- **latency:** upload to finished (includes waiting in the queue), median and 95th percentile;
- **processing time** (started to finished) per reading path, from the database;
- **memory and CPU:** `docker stats` every few seconds, peak per container;
- outcomes (statuses, decisions) and `fsck` afterwards.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import select

from documind.config import DEFAULT_DATABASE_URL
from documind.storage import db
from documind.storage.models import Extraction
from documind.synth.invoice import make_invoice
from documind.synth.receipt import make_receipt

API = "http://127.0.0.1:8077"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bench = _load("make_bench_v0", ROOT / "scripts" / "make_bench_v0.py")


def documents() -> list[tuple[str, str, bytes]]:
    docs = [("text", f"inv-{s}.pdf", make_invoice(s).pdf) for s in range(7000, 7040)]
    docs += [("text", f"rcp-{s}.pdf", make_receipt(s).pdf) for s in range(7100, 7140)]
    docs += [
        ("scan", f"scan-{s}.pdf", bench.scan_pdf(s, bench.SCANS[s % len(bench.SCANS)]))
        for s in range(7200, 7260)
    ]
    docs += [
        ("photo", f"photo-{s}.jpg", bench.photo_jpeg(s, bench.PHOTOS[s % len(bench.PHOTOS)]))
        for s in range(7300, 7360)
    ]
    return docs


def upload(name: str, data: bytes) -> dict:
    boundary = "documindload"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + data
        + f"\r\n--{boundary}--\r\n".encode()
    )
    request = urllib.request.Request(
        f"{API}/v1/documents",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def _mib(text: str) -> float:
    number = float("".join(c for c in text if c.isdigit() or c == "."))
    return (
        number
        * {"GiB": 1024, "MiB": 1, "KiB": 1 / 1024, "B": 1 / 1048576}[
            next(u for u in ("GiB", "MiB", "KiB", "B") if text.strip().endswith(u))
        ]
    )


class Sampler(threading.Thread):
    """Peak memory and CPU per container, from `docker stats` every few seconds."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak_mib: dict[str, float] = defaultdict(float)
        self.peak_cpu: dict[str, float] = defaultdict(float)
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            out = subprocess.run(
                [
                    "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{.Name}}|{{.MemUsage}}|{{.CPUPerc}}",
                ],
                capture_output=True,
                text=True,
            ).stdout
            for line in out.splitlines():
                name, mem, cpu = line.split("|")
                if not name.startswith("documind-"):
                    continue
                self.peak_mib[name] = max(self.peak_mib[name], _mib(mem.split("/")[0]))
                self.peak_cpu[name] = max(self.peak_cpu[name], float(cpu.rstrip("%") or 0))
            self.stop.wait(2)


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    docs = documents()
    suffix = f"\n%load-{args.label}-{time.time_ns()}".encode()
    sampler = Sampler()
    sampler.start()
    started = time.time()
    jobs = []
    for kind, name, data in docs:
        reply = upload(name, data + suffix)
        jobs.append((kind, uuid.UUID(reply["id"])))
    uploaded = time.time() - started
    print(f"uploaded {len(jobs)} in {uploaded:.0f} s", flush=True)
    ids = [i for _, i in jobs]
    while True:
        with db.session_scope(DEFAULT_DATABASE_URL) as session:
            rows = session.execute(
                select(
                    Extraction.id, Extraction.status, Extraction.action, Extraction.created_at,
                    Extraction.started_at, Extraction.finished_at, Extraction.result,
                ).where(Extraction.id.in_(ids))
            ).all()  # fmt: skip
        pending = sum(r.status in ("queued", "running") for r in rows)
        if not pending:
            break
        print(
            f"  {len(rows) - pending}/{len(rows)} done after {time.time() - started:.0f} s",
            flush=True,
        )
        time.sleep(15)
    sampler.stop.set()
    sampler.join(10)
    by_id = {r.id: r for r in rows}
    first = min(r.created_at for r in rows)
    last = max(r.finished_at for r in rows if r.finished_at)
    wall = (last - first).total_seconds()
    latency = [(r.finished_at - r.created_at).total_seconds() for r in rows if r.finished_at]
    processing = defaultdict(list)
    for kind, i in jobs:
        r = by_id[i]
        if r.started_at and r.finished_at:
            processing[kind].append((r.finished_at - r.started_at).total_seconds())
    report = {
        "label": args.label,
        "documents": len(rows),
        "mix": dict(Counter(k for k, _ in jobs)),
        "wall_seconds": round(wall),
        "documents_per_minute": round(60 * len(rows) / wall, 2),
        "latency_seconds": {"p50": percentile(latency, 0.5), "p95": percentile(latency, 0.95)},
        "processing_seconds": {
            k: {
                "p50": percentile(v, 0.5),
                "p95": percentile(v, 0.95),
                "mean": round(statistics.mean(v), 1),
            }
            for k, v in processing.items()
        },
        "statuses": dict(Counter(r.status for r in rows)),
        "decisions": dict(Counter(r.action for r in rows if r.action)),
        "llm_calls": sum(
            bool(r.result and (r.result.get("llm") or {}).get("seconds")) for r in rows
        ),
        "peak_memory_mib": {k: round(v) for k, v in sorted(sampler.peak_mib.items())},
        "peak_cpu_percent": {k: round(v) for k, v in sorted(sampler.peak_cpu.items())},
        "upload_seconds": round(uploaded),
    }
    print(json.dumps(report, indent=1))
    OUT.mkdir(exist_ok=True)
    (OUT / f"report_{args.label}.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
