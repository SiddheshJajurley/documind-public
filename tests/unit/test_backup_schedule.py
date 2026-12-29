"""Sprint 1, S1: the backup job's decisions (docker/prod/backup.sh `due` and `health`), run with a
fake clock (NOW) in a temporary backups folder. Needs a POSIX sh with GNU date (Linux, or Git
for Windows); skipped otherwise."""

import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "prod" / "backup.sh"
SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX sh (Linux or Git for Windows)")


def epoch(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())


def run(command: str, backups: Path, now: str, **env) -> subprocess.CompletedProcess:
    variables = os.environ | {
        "BACKUPS": str(backups).replace("\\", "/"),
        "NOW": str(epoch(now)),
        "TZ": "UTC",
        "BACKUP_AT": "02:30",
    }
    variables |= {k: str(v) for k, v in env.items()}
    return subprocess.run(
        [SH, str(SCRIPT).replace("\\", "/"), command],
        capture_output=True,
        text=True,
        env=variables,
        timeout=30,
        check=False,
    )


def due(backups: Path, now: str) -> str:
    result = run("due", backups, now)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def stamp(backups: Path, name: str, when: str) -> None:
    (backups / name).write_text(when + "Z\n")


@pytest.fixture
def backups(tmp_path) -> Path:
    folder = tmp_path / "backups"
    folder.mkdir()
    return folder


def test_a_first_start_backs_up_at_once(backups) -> None:
    assert due(backups, "2026-11-14T12:00:00") == "yes"


def test_one_backup_per_slot(backups) -> None:
    stamp(backups, "LAST_OK", "2026-11-14T02:31:00")
    assert due(backups, "2026-11-14T12:00:00") == "no"  # today's 02:30 is done
    assert due(backups, "2026-11-15T02:29:00") == "no"  # tomorrow's has not come yet
    assert due(backups, "2026-11-15T02:30:00") == "yes"


def test_a_missed_slot_is_made_up_after_a_sleep(backups) -> None:
    """The laptop slept through 02:30 for three nights: the first poll after waking backs up."""
    stamp(backups, "LAST_OK", "2026-11-11T04:47:32")
    assert due(backups, "2026-11-14T15:50:00") == "yes"


def test_before_todays_slot_yesterdays_counts(backups) -> None:
    stamp(backups, "LAST_OK", "2026-11-13T09:00:00")  # after yesterday's 02:30
    assert due(backups, "2026-11-14T01:00:00") == "no"
    stamp(backups, "LAST_OK", "2026-11-13T01:00:00")  # before yesterday's 02:30
    assert due(backups, "2026-11-14T01:00:00") == "yes"


def test_a_failure_is_retried_but_not_every_minute(backups) -> None:
    stamp(backups, "LAST_OK", "2026-11-13T02:30:00")
    stamp(backups, "LAST_ATTEMPT", "2026-11-14T02:30:00")  # it failed
    assert due(backups, "2026-11-14T02:40:00") == "no"
    assert due(backups, "2026-11-14T02:46:00") == "yes"


def test_health_fails_when_the_last_backup_is_too_old(backups) -> None:
    assert run("health", backups, "2026-11-14T12:00:00").returncode == 1  # never backed up
    stamp(backups, "LAST_OK", "2026-11-14T02:31:00")
    assert run("health", backups, "2026-11-15T03:00:00").returncode == 0
    old = run("health", backups, "2026-11-15T05:00:00")  # 26.5 hours
    assert old.returncode == 1 and "hours old" in old.stdout


def test_health_fails_after_a_failed_backup(backups) -> None:
    stamp(backups, "LAST_OK", "2026-11-14T02:31:00")
    stamp(backups, "LAST_ERROR", "2026-11-14T03:00:00")
    failed = run("health", backups, "2026-11-14T04:00:00")
    assert failed.returncode == 1 and "failed" in failed.stdout


def test_the_backup_time_is_local_time(backups) -> None:
    """BACKUP_AT is read in TZ: 02:30 in UTC+5:30 is 21:00 UTC the day before. The zone is the
    POSIX form scripts/init_prod.py writes (production: "LOCAL-05:30"), so no tz database."""
    stamp(backups, "LAST_OK", "2026-11-13T20:00:00")
    run_env = {"TZ": "LOCAL-05:30"}
    result = run("due", backups, "2026-11-13T21:10:00", **run_env)
    assert result.stdout.strip() == "yes"
