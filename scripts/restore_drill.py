"""Restore drill (Stage 6.4, docs/runbooks/production.md): restore the newest backup into a
scratch database inside the production database container, compare its row counts with the live
database, then drop the scratch database. The live data is never written.

    python scripts/restore_drill.py

Exit 0 when the database restores, contains the expected application tables and at least one
user, and every file the restored database refers to is in `blobs.tar.gz` with the right
content; 1 otherwise. Row counts are reported against live counts, but differences are
informational: rows may have been inserted or deleted since the backup. It prints how long each
part took (sprint 1, S1: a recovery time measured, not assumed).

The dump is taken before the files archive (`docker/prod/backup.sh`), so the two are not one
atomic snapshot: a file uploaded in between is extra in the archive (harmless); a document
deleted in between leaves a row whose file the archive lacks. That case is reported as
`missing`, never passed silently.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-p", "documind-prod", "-f", "compose.prod.yaml",
           "--env-file", "var/prod.env"]  # fmt: skip
TABLES = ("documents", "extractions", "review_events", "users")
SCRATCH = "documind_drill"


def run(*args: str, stdin: bytes | None = None) -> str:
    out = subprocess.run([*COMPOSE, *args], cwd=ROOT, input=stdin, capture_output=True, check=True)
    return out.stdout.decode()


def psql(database: str, sql: str) -> str:
    return run("exec", "-T", "db", "psql", "-U", "documind", "-d", database, "-tAc", sql).strip()


def counts(database: str) -> dict[str, int]:
    return {t: int(psql(database, f"SELECT count(*) FROM {t}")) for t in TABLES}


def row_deltas(restored: dict[str, int], live: dict[str, int]) -> dict[str, int]:
    """Live minus restored counts; positive means rows added since backup, negative deleted."""
    return {table: live[table] - restored[table] for table in TABLES}


def referenced(database: str) -> set[str]:
    """Every file the database refers to: originals and page images."""
    rows = psql(
        database,
        "SELECT sha256 FROM documents UNION "
        "SELECT page_image_sha256 FROM extractions WHERE page_image_sha256 IS NOT NULL",
    )
    return {line.strip() for line in rows.splitlines() if line.strip()}


def check_files(archive: Path, wanted: set[str]) -> dict:
    """Read the archive once: which referenced files are there, and intact."""
    present, corrupt, extra = set(), set(), 0
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = Path(member.name).name
            if not member.isfile() or len(name) != 64:
                continue
            if name not in wanted:
                extra += 1
                continue
            digest = hashlib.sha256(tar.extractfile(member).read()).hexdigest()
            (present if digest == name else corrupt).add(name)
    missing = wanted - present - corrupt
    return {"referenced": len(wanted), "present": len(present), "missing": sorted(missing),
            "corrupt": sorted(corrupt), "extra_in_archive": extra}  # fmt: skip


def main() -> int:
    backups = sorted(
        (p for p in (ROOT / "var" / "backups").glob("*-*") if (p / "documind.dump").is_file()),
        key=lambda p: p.name.split("-", 1)[1],
    )
    if not backups:
        print("no backup in var/backups", file=sys.stderr)
        return 1
    newest = backups[-1]
    dump = (newest / "documind.dump").read_bytes()
    started = time.perf_counter()
    psql("postgres", f"DROP DATABASE IF EXISTS {SCRATCH}")
    psql("postgres", f"CREATE DATABASE {SCRATCH}")
    try:
        run("exec", "-T", "db", "sh", "-c", "cat > /tmp/drill.dump", stdin=dump)
        run("exec", "-T", "db", "pg_restore", "-U", "documind", "-d", SCRATCH, "--no-owner",
            "/tmp/drill.dump")  # fmt: skip
        restore_seconds = time.perf_counter() - started
        restored, live = counts(SCRATCH), counts("documind")
        wanted = referenced(SCRATCH)
    finally:
        run("exec", "-T", "db", "rm", "-f", "/tmp/drill.dump")
        psql("postgres", f"DROP DATABASE IF EXISTS {SCRATCH}")
    checked = time.perf_counter()
    files = check_files(newest / "blobs.tar.gz", wanted)
    files_seconds = time.perf_counter() - checked
    deltas = row_deltas(restored, live)
    ok = restored["users"] > 0 and not files["missing"] and not files["corrupt"]
    print(json.dumps({
        "backup": newest.name, "restored": restored, "live": live,
        "row_deltas_live_minus_restored": deltas, "files": files,
        "seconds": {"database_restore": round(restore_seconds, 1),
                    "files_check": round(files_seconds, 1),
                    "total": round(time.perf_counter() - started, 1)},
        "ok": ok,
    }))  # fmt: skip
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
