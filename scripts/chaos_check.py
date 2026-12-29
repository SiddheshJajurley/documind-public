"""Stage 4.3 exit test on the running stack: crash a worker mid-job and delete a document
mid-processing, then `fsck` must be clean (docs/PHASE4_DESIGN.md).

    python scripts/chaos_check.py          # needs: docker compose -p documind up -d

1. Upload 5 receipt photos (fresh bytes, so nothing is deduplicated).
2. As soon as one is `running`, kill the worker process (SIGKILL); the container exits, Compose
   restarts it, and the stalled-job retrier re-queues the killed job.
3. Upload one more; as soon as it is `running`, delete its document through the API.
4. Wait until nothing is queued or running, then run `admin fsck` inside the worker container.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:8077"
ROOT = Path(__file__).resolve().parents[1]
# Run inside the worker container: SIGKILL the process whose command line is exactly
# "python -m documind worker" (not this script, whose own command line also contains those words).
KILL_WORKER = r"""
import os, signal
for pid in filter(str.isdigit, os.listdir('/proc')):
    try:
        cmd = open(f'/proc/{pid}/cmdline', 'rb').read()
    except OSError:
        continue
    if cmd == b'python\0-m\0documind\0worker\0':
        os.kill(int(pid), signal.SIGKILL)
"""
PHOTOS = sorted((ROOT / "var" / "bench-v0" / "dev").glob("rcp-photo-*.jpg"))


def call(method: str, path: str, data: bytes | None = None, headers: dict | None = None) -> dict:
    request = urllib.request.Request(API + path, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read() or b"{}")


def upload(data: bytes, name: str) -> dict:
    boundary = "documindchaos"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + data
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return call(
        "POST", "/v1/documents", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )


def status(extraction_id: str) -> str:
    return call("GET", f"/v1/extractions/{extraction_id}")["status"]


def wait_running(extraction_id: str, timeout: float = 300) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if status(extraction_id) == "running":
            return
        time.sleep(0.5)
    raise RuntimeError(f"{extraction_id} never started")


def main() -> None:
    stamp = str(time.time_ns()).encode()
    jobs = [
        upload(p.read_bytes() + b"chaos" + stamp + bytes([k]), p.name)
        for k, p in enumerate(PHOTOS[:5])
    ]
    print("uploaded", len(jobs), flush=True)
    wait_running(jobs[0]["id"])
    # Kill the worker *process* (SIGKILL, like an out-of-memory kill), not the container: a
    # `docker kill` is a deliberate stop, after which Docker does not restart the container.
    subprocess.run(
        ["docker", "exec", "documind-worker-1", "python", "-c", KILL_WORKER],
        check=True,
        capture_output=True,
    )
    killed_at = time.time()
    print("worker killed while", jobs[0]["id"], "was running", flush=True)
    victim = upload(PHOTOS[5].read_bytes() + b"chaos-delete" + stamp, PHOTOS[5].name)
    wait_running(victim["id"], timeout=600)
    deleted = call(
        "DELETE", f"/v1/documents/{victim['document_id']}?by=chaos&reason=mid-processing"
    )
    print("deleted mid-processing:", deleted["deleted"], flush=True)
    deadline = time.time() + 900
    while time.time() < deadline:
        states = [status(j["id"]) for j in jobs]
        if not any(s in ("queued", "running") for s in states):
            break
        time.sleep(5)
    print("final states:", states, f"(settled {time.time() - killed_at:.0f} s after the kill)")
    attempts = call("GET", f"/v1/extractions/{jobs[0]['id']}")["attempts"]
    print("killed job's attempts:", attempts)
    fsck = subprocess.run(
        ["docker", "compose", "-p", "documind", "exec", "-T", "worker",
         "python", "-m", "documind", "admin", "fsck"],
        capture_output=True, text=True, cwd=ROOT,
    )  # fmt: skip
    report = json.loads(fsck.stdout[fsck.stdout.index("{") :])
    print("fsck:", json.dumps({k: report[k] for k in ("clean", "checked", "problems")}))


if __name__ == "__main__":
    main()
