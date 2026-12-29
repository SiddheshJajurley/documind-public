"""E12: does the queue lose or duplicate work when a worker is killed mid-job? (ADR-0010)

    python experiments/E12-queue-spike/run.py

Needs the Compose stack (docs/STAGE_1_6_DESIGN.md) and bench-v0 (scripts/make_bench_v0.py).
The script itself:
1. restarts the stack's workers with DOCUMIND_DATE_ORDER=DMY and 2 workers, and empties the
   DocuMind tables and queue (only the `documind` project: other containers are never touched);
2. uploads 50 bench-v0 dev documents over HTTP (20 text PDFs, 15 scans, 15 photos);
3. kills worker 1 with `docker kill` (SIGKILL, no clean shutdown) as soon as it is running OCR
   (a tesseract process inside it), and leaves it dead;
4. samples every worker's heartbeat each second, to see whether CPU-bound jobs stall it;
5. waits until every extraction has finished, then checks: none lost, one job and one result
   per extraction, the killed job re-run, and the field results scored against the gold;
6. checks the queueing lock: a second job with the same lock is refused.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psycopg

from documind.evaluation.fields import FIELD_TYPES, pool, score_field

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "output"
API = "http://127.0.0.1:8077"
DSN = "postgresql://documind:documind@127.0.0.1:55432/documind"
PROJECT = ["docker", "compose", "-p", "documind"]
TIMEOUT_S = 900


def sh(*args: str, env: dict | None = None) -> str:
    result = subprocess.run(
        args, cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})}
    )
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed: {result.stderr[-2000:]}")
    return result.stdout


def pick_documents() -> list[dict]:
    manifest = ROOT / "eval" / "manifests" / "bench-v0-dev.jsonl"
    entries = [json.loads(line) for line in manifest.read_text().splitlines() if line.strip()]
    pdfs = [e for e in entries if e["id"].startswith("inv-pdf")][:20]
    scans = [e for e in entries if e["id"].startswith("inv-scan")][:15]
    photos = [e for e in entries if e["id"].startswith("rcp-photo")][:15]
    # Interleave so slow and fast jobs are mixed in the queue.
    mixed = []
    for k in range(20):
        for group in (scans, photos, pdfs):
            if k < len(group):
                mixed.append(group[k])
    return mixed


def reset_stack() -> None:
    env = {"DOCUMIND_DATE_ORDER": "DMY"}
    sh(*PROJECT, "up", "-d", "--scale", "worker=2", env=env)
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("TRUNCATE extractions, documents")
        conn.execute("DELETE FROM procrastinate_jobs")
    # Restart workers so both start clean and register fresh heartbeats.
    sh(*PROJECT, "restart", "worker", env=env)
    time.sleep(3)


def worker_containers() -> list[str]:
    out = sh(*PROJECT, "ps", "--format", "{{.Name}}", "worker")
    return sorted(name for name in out.split() if name)


def running_tesseract(container: str) -> bool:
    try:
        return "tesseract" in sh("docker", "top", container)
    except RuntimeError:
        return False


def upload(entry: dict) -> dict:
    path = ROOT / entry["path"]
    with path.open("rb") as f:
        r = httpx.post(f"{API}/v1/documents", files={"file": (path.name, f)}, timeout=60)
    r.raise_for_status()
    return {"entry": entry, **r.json()}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    docs = pick_documents()
    reset_stack()
    workers = worker_containers()
    assert len(workers) == 2, workers
    victim = workers[0]

    started = time.perf_counter()
    with ThreadPoolExecutor(8) as pool_:
        uploads = list(pool_.map(upload, docs))
    print(f"uploaded {len(uploads)} documents in {time.perf_counter() - started:.1f}s", flush=True)

    # Kill the victim as soon as it runs OCR; sample heartbeats every second throughout.
    killed_at, heartbeats = None, []
    deadline = time.time() + TIMEOUT_S
    with psycopg.connect(DSN, autocommit=True) as conn:
        while time.time() < deadline:
            if killed_at is None and running_tesseract(victim):
                running = conn.execute(
                    "SELECT id FROM extractions WHERE status = 'running'"
                ).fetchall()
                sh("docker", "kill", victim)
                killed_at = dt.datetime.now(dt.UTC)
                print(
                    f"killed {victim} at {killed_at:%H:%M:%S} ({len(running)} running)", flush=True
                )
            heartbeats.append(
                (
                    time.time(),
                    conn.execute("SELECT id, last_heartbeat FROM procrastinate_workers").fetchall(),
                )
            )
            open_ = conn.execute(
                "SELECT count(*) FROM extractions WHERE status IN ('queued', 'running')"
            ).fetchone()[0]
            if open_ == 0 and killed_at is not None:
                break
            time.sleep(1)
        rows = conn.execute(
            """SELECT e.id, e.status, e.attempts, e.started_at, e.finished_at, e.result,
                      e.error_code, d.sha256
                 FROM extractions e JOIN documents d ON d.id = e.document_id"""
        ).fetchall()
        jobs = conn.execute(
            """SELECT args->>'extraction_id', status, attempts FROM procrastinate_jobs
                WHERE task_name = 'process_document'"""
        ).fetchall()
    elapsed = time.perf_counter() - started

    report = analyse(uploads, rows, jobs, heartbeats, killed_at, elapsed, victim)
    report["queueing_lock"] = check_queueing_lock()
    report["dedup_reupload"] = check_reupload(uploads[0])
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    print(
        json.dumps({k: v for k, v in report.items() if k != "per_document"}, indent=1, default=str)
    )


def analyse(uploads, rows, jobs, heartbeats, killed_at, elapsed, victim) -> dict:
    by_id = {str(r[0]): r for r in rows}
    jobs_per_extraction: dict[str, list] = {}
    for extraction_id, status, attempts in jobs:
        jobs_per_extraction.setdefault(extraction_id, []).append((status, attempts))
    outcomes, per_document = [], []
    for u in uploads:
        row = by_id.get(u["id"])
        gold = json.loads((ROOT / u["entry"]["gold"]).read_text())["fields"]
        result = row[5] if row else None
        fields = (result or {}).get("fields", {})
        doc_outcomes = [
            score_field(n, fields.get(n, {}).get("value"), gold.get(n)) for n in FIELD_TYPES
        ]
        outcomes += doc_outcomes
        per_document.append(
            {
                "id": u["entry"]["id"],
                "extraction": u["id"],
                "status": row[1] if row else "LOST",
                "attempts": row[2] if row else None,
                "jobs": jobs_per_extraction.get(u["id"], []),
                "wrong_fields": [o.field for o in doc_outcomes if o.wrong],
            }
        )
    rerun = [d for d in per_document if (d["attempts"] or 0) >= 2]
    requeue_delay = None
    if killed_at and rerun:
        restarts = [by_id[d["extraction"]][3] for d in rerun if by_id[d["extraction"]][3]]
        if restarts:
            requeue_delay = round((min(restarts) - killed_at).total_seconds(), 1)
    prf = pool(outcomes)
    return {
        "documents": len(uploads),
        "elapsed_s": round(elapsed, 1),
        "killed_worker": victim,
        "killed_at": killed_at,
        "statuses": _count(d["status"] for d in per_document),
        "lost": sum(d["status"] in ("LOST", "queued", "running") for d in per_document),
        "extractions_with_more_than_one_job": sum(len(d["jobs"]) > 1 for d in per_document),
        "rerun_after_kill": [{"id": d["id"], "attempts": d["attempts"]} for d in rerun],
        "seconds_from_kill_to_rerun_start": requeue_delay,
        "fields": {
            "micro_f1": round(prf.f1, 4) if prf.f1 is not None else None,
            "wrong_values": prf.fp,
        },
        "heartbeat_max_gap_s": heartbeat_gaps(heartbeats),
        "per_document": per_document,
    }


def heartbeat_gaps(samples) -> dict:
    """Per worker, the longest time between two consecutive heartbeats it actually sent. Time
    after a worker's last heartbeat (it died, or stopped) is not a gap. Workers that sent no
    heartbeat during the run (left over from before it) are not listed."""
    changes: dict[int, list[float]] = {}
    seen: dict[int, object] = {}
    for t, rows in samples:
        for worker_id, beat in rows:
            if worker_id in seen and seen[worker_id] != beat:
                changes.setdefault(worker_id, []).append(t)
            seen[worker_id] = beat
    return {
        str(w): round(max(b - a for a, b in zip(ts, ts[1:], strict=False)), 1)
        if len(ts) > 1
        else None
        for w, ts in changes.items()
    }


def check_queueing_lock() -> dict:
    """Two jobs with the same lock on a queue no worker listens to: the second is refused."""
    from procrastinate.exceptions import AlreadyEnqueued

    from documind.jobs.tasks import job_app, process_document

    lock = f"e12-lock-test:{uuid.uuid4()}"
    refused = False
    with job_app.open():
        deferrer = process_document.configure(queueing_lock=lock, queue="e12-nobody-listens")
        first = deferrer.defer(extraction_id=str(uuid.uuid4()))
        try:
            deferrer.defer(extraction_id=str(uuid.uuid4()))
        except AlreadyEnqueued:
            refused = True
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("DELETE FROM procrastinate_jobs WHERE queue_name = 'e12-nobody-listens'")
    return {"first_job": first, "second_refused": refused}


def check_reupload(first: dict) -> dict:
    again = upload(first["entry"])
    return {"same_extraction": again["id"] == first["id"], "deduplicated": again["deduplicated"]}


def _count(values) -> dict:
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return counts


if __name__ == "__main__":
    main()
