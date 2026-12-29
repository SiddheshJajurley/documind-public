"""`python -m documind start` and `doctor`: run DocuMind on this computer without knowing Docker
(ADR-0077). They only call the documented Compose commands (docs/runbooks/production.md), always
for the project `documind-prod`, and never delete anything.

**lite** runs without the local LLM (about 0.9 GB of memory and a 1.3 GB model less). It is the
default for a new installation. **full** adds the LLM, which fills fields the rules did not find;
it never confirms a value itself (ADR-0032). An installation keeps its mode until `start --lite`
or `--full` changes it; one made before this command has none set and stays full.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

URL = "https://documind.localhost:8443"
PROJECT = "documind-prod"
COMPOSE_FILE, ENV_FILE = "compose.prod.yaml", "var/prod.env"
COMPOSE = ("docker", "compose", "-p", PROJECT, "-f", COMPOSE_FILE, "--env-file", ENV_FILE)
IMAGE = "documind/app:0.1.0"
MODEL = "var/models/Qwen3.5-2B-Q4_K_M.gguf"
MODES = {
    "lite": {"DOCUMIND_LLM_MODE": "off", "DOCUMIND_LLM_SCALE": "0"},
    "full": {"DOCUMIND_LLM_MODE": "fill", "DOCUMIND_LLM_SCALE": "1"},
}
MIN_FREE_GB = 5
MIN_DOCKER_GB = {"lite": 4, "full": 6}
BACKUP_MAX_HOURS = 26  # as the backup service's own health check
READY_SECONDS = 180

# (command, stream) -> (exit code, output). `stream`: show it, and let it ask questions.
Run = Callable[[Sequence[str], bool], tuple[int, str]]


class CannotStart(RuntimeError):
    """What is missing, and what to do about it."""


def run_command(root: Path) -> Run:
    def run(command: Sequence[str], stream: bool = False) -> tuple[int, str]:
        try:
            done = subprocess.run(
                list(command), cwd=root, text=True, encoding="utf-8", errors="replace",
                capture_output=not stream, check=False, timeout=None if stream else 60,
            )  # fmt: skip
        except FileNotFoundError:
            return 127, f"{command[0]}: not installed"
        except subprocess.TimeoutExpired:
            return 124, f"{command[0]}: no answer within 60 s"
        return done.returncode, "" if stream else (done.stdout or "") + (done.stderr or "")

    return run


def find_root(start: Path | None = None) -> Path:
    """The DocuMind folder: this directory or one above it."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / COMPOSE_FILE).is_file():
            return folder
    raise CannotStart(f"{COMPOSE_FILE} not found: run this from the DocuMind folder")


# ---------------------------------------------------------------- settings


def posix_tz() -> str:
    """The laptop's current UTC offset as a POSIX TZ string ("LOCAL-05:30" is UTC+5:30)."""
    offset = time.localtime().tm_gmtoff
    sign = "-" if offset >= 0 else "+"  # POSIX counts west of Greenwich as positive
    hours, minutes = divmod(abs(offset) // 60, 60)
    return f"LOCAL{sign}{hours:02d}:{minutes:02d}"


def create_env(root: Path, mode: str | None = None) -> bool:
    """var/prod.env with new secrets. False, and nothing written, when it exists: replacing it
    would lock the database out."""
    path = root / ENV_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    (root / "var" / "backups").mkdir(exist_ok=True)
    text = (
        "# DocuMind production secrets. Never commit, never share.\n"
        f"POSTGRES_PASSWORD={secrets.token_urlsafe(32)}\n"
        f"DOCUMIND_API_KEY={secrets.token_urlsafe(32)}\n"
        f"BACKUP_TZ={posix_tz()}\n"
    )
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(with_mode(text, mode) if mode else text)
    except FileExistsError:
        return False
    return True


def with_mode(text: str, mode: str) -> str:
    """The settings file's text with the mode set; every other line stays as it is."""
    kept = [line for line in text.splitlines() if line.split("=", 1)[0].strip() not in MODES[mode]]
    return "\n".join(kept + [f"{k}={v}" for k, v in MODES[mode].items()]) + "\n"


def mode_of(text: str) -> str:
    found = re.search(r"^\s*DOCUMIND_LLM_MODE\s*=\s*(\w+)", text, re.MULTILINE)
    return "lite" if found and found[1] == "off" else "full"


# ---------------------------------------------------------------- start


def start(
    root: Path, mode: str | None, build: bool, run: Run, say=print, ask=None, sleep=time.sleep
) -> int:
    """`mode`: change to lite or full; None keeps what is set. `ask`: a prompt for the first
    admin's name; None when nobody can answer."""
    code, _ = run(("docker", "info", "--format", "{{.ServerVersion}}"), False)
    if code:
        raise CannotStart("Docker is not running: start Docker Desktop, wait until it is ready")
    if create_env(root, mode or "lite"):
        say(f"Created {ENV_FILE} with new passwords. Keep it private: losing it locks the data.")
    env = root / ENV_FILE
    text = env.read_text(encoding="utf-8")
    chosen = mode or mode_of(text)
    if chosen == "full" and not (root / MODEL).is_file():
        raise CannotStart(
            f"{MODEL} is missing. Download it with: python scripts/fetch_models.py qwen3.5-2b\n"
            "Or start without the LLM: python -m documind start --lite"
        )
    if mode and with_mode(text, mode) != text:
        env.write_text(with_mode(text, mode), encoding="utf-8", newline="\n")
    build = build or run(("docker", "image", "inspect", IMAGE), False)[0] != 0
    say(f"Starting DocuMind ({chosen})" + (", building it first (some minutes)" if build else ""))
    if build and services(run).get("db"):  # an upgrade: new code may change the database
        say("Backing up first")
        if run((*COMPOSE, "exec", "-T", "backup", "sh", "/backup.sh", "once"), True)[0]:
            raise CannotStart(
                "Nothing was changed: the backup before the upgrade failed. Start the current "
                "version (without --build), then look at: python -m documind doctor"
            )
    if run((*COMPOSE, "up", "-d", *(("--build",) if build else ())), True)[0]:
        raise CannotStart("Docker could not start it. Next: python -m documind doctor")
    for _ in range(READY_SECONDS // 3):
        if services(run).get("api", {}).get("Health") == "healthy":
            break
        sleep(3)
    else:
        raise CannotStart("It started but does not answer. Next: python -m documind doctor")
    admins = has_admin(run)
    if admins is False:
        name = ask("Name for the first admin account: ").strip() if ask else ""
        if not name:
            say("No admin account yet. Run this command again in a terminal to create one.")
            return 1
        command = ("python", "-m", "documind", "admin", "user", "add", name, "--role", "admin")
        if run((*COMPOSE, "exec", "api", *command), True)[0]:
            raise CannotStart("The account was not created. Run this command again.")
    say(f"DocuMind is running: {URL}")
    return 0


def services(run: Run) -> dict[str, dict]:
    """Every service of the stack by name, as `docker compose ps` reports it."""
    code, out = run((*COMPOSE, "ps", "-a", "--format", "json"), False)
    if code:
        return {}
    found = {}
    for line in out.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue  # a warning, not a service
        for one in item if isinstance(item, list) else [item]:
            if isinstance(one, dict) and "Service" in one:
                found[one["Service"]] = one
    return found


def _in_api(run: Run, *command: str):
    """A documind command's JSON answer from inside the stack, or None."""
    code, out = run((*COMPOSE, "exec", "-T", "api", "python", "-m", "documind", *command), False)
    if code:
        return None
    try:
        return json.loads(out[min(i for i in (out.find("["), out.find("{")) if i >= 0) :])
    except ValueError:
        return None


def has_admin(run: Run) -> bool | None:
    """None: could not be asked."""
    users = _in_api(run, "admin", "user", "list")
    if not isinstance(users, list):
        return None
    return any(u.get("role") == "admin" and not u.get("disabled") for u in users)


# ---------------------------------------------------------------- doctor


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""


def doctor(root: Path, run: Run, now: float | None = None) -> list[Check]:
    """What is wrong, most basic first, each with what to do. Reads only."""
    code, out = run(("docker", "info", "--format", "{{.MemTotal}}"), False)
    if code:
        return [Check("Docker", False, "not running or not installed", "Start Docker Desktop")]
    checks = [Check("Docker", True, "running")]
    env = root / ENV_FILE
    if not env.is_file():
        return [*checks, Check("Settings", False, f"{ENV_FILE} is missing",
                               "python -m documind start")]  # fmt: skip
    mode = mode_of(env.read_text(encoding="utf-8"))
    checks.append(Check("Settings", True, f"{mode} mode"))
    if out.strip().isdigit():
        memory = int(out) / 2**30
        checks.append(Check(
            "Memory for Docker", memory >= MIN_DOCKER_GB[mode] - 0.5, f"{memory:.1f} GB",
            f"{mode} mode needs {MIN_DOCKER_GB[mode]} GB: raise Docker's limit"
            + (" or use: python -m documind start --lite" if mode == "full" else ""),
        ))  # fmt: skip
    free = shutil.disk_usage(root).free / 2**30
    checks.append(Check("Disk space", free >= MIN_FREE_GB, f"{free:.0f} GB free",
                        f"Free at least {MIN_FREE_GB} GB"))  # fmt: skip
    if mode == "full":
        checks.append(Check("LLM model file", (root / MODEL).is_file(), MODEL,
                            "python scripts/fetch_models.py qwen3.5-2b"))  # fmt: skip
    running = services(run)
    wanted = ("db", "api", "worker", "caddy", "backup", *(("llm",) if mode == "full" else ()))
    for name in wanted:
        checks.append(_service(name, running.get(name)))
    if running.get("api", {}).get("State") == "running":
        checks += _inside(run)
    checks.append(_backup(root, now or time.time()))
    return checks


def _service(name: str, service: dict | None) -> Check:
    if service is None:
        return Check(f"Service {name}", False, "not there", "python -m documind start")
    state, health = service.get("State", "?"), service.get("Health") or ""
    ok = state == "running" and health in ("", "healthy", "starting")
    logs = f"docker compose -p {PROJECT} -f {COMPOSE_FILE} --env-file {ENV_FILE} logs --tail 50"
    return Check(f"Service {name}", ok, f"{state} {health}".strip(), f"{logs} {name}")


def _inside(run: Run) -> list[Check]:
    status = _in_api(run, "admin", "status")
    if not isinstance(status, dict):
        return [Check("Inside DocuMind", False, "no answer (or a version without `admin status`)",
                      "python -m documind start --build")]  # fmt: skip
    seen, failed, lost = status["worker_seen_seconds"], status["failed"], status["lost"]
    requeue = (
        f"docker compose -p {PROJECT} -f {COMPOSE_FILE} --env-file {ENV_FILE} exec api"
        " python -m documind admin requeue"
    )
    return [
        Check("Database version", status["migration"] == status["migration_wanted"],
              f"{status['migration']} (wanted {status['migration_wanted']})",
              "python -m documind start"),
        Check("Worker", status["worker_alive"],
              "never seen" if seen is None else f"last seen {seen:.0f} s ago",
              "python -m documind start"),
        Check("Documents", not failed and not lost,
              f"{status['waiting']} waiting, {failed} failed, {lost} without a job", requeue),
        Check("Admin account", status["admins"] > 0, f"{status['admins']} active",
              "python -m documind start"),
    ]  # fmt: skip


def _backup(root: Path, now: float) -> Check:
    folder = root / "var" / "backups"
    command = "docker compose -p documind-prod -f compose.prod.yaml --env-file var/prod.env"
    fix = f"{command} exec backup sh /backup.sh once"
    if (folder / "LAST_ERROR").exists():
        return Check("Backup", False, "the last one failed", fix)
    try:
        stamp = (folder / "LAST_OK").read_text(encoding="utf-8").strip().replace("Z", "+00:00")
        hours = (now - dt.datetime.fromisoformat(stamp).timestamp()) / 3600
    except (OSError, ValueError):
        return Check("Backup", False, "none yet", fix)
    return Check("Backup", hours < BACKUP_MAX_HOURS, f"{hours:.0f} hours old", fix)


def show(checks: list[Check], say=print) -> int:
    for check in checks:
        say(f"{'OK     ' if check.ok else 'PROBLEM'} {check.name}: {check.detail}")
        if not check.ok:
            say(f"        Fix: {check.fix}")
    problems = sum(not c.ok for c in checks)
    say("Everything works." if not problems else f"{problems} problem(s).")
    return 1 if problems else 0


def main(command: str, mode: str | None = None, build: bool = False) -> int:
    try:
        root = find_root()
        run = run_command(root)
        if command == "doctor":
            return show(doctor(root, run))
        return start(root, mode, build, run, ask=input if sys.stdin.isatty() else None)
    except CannotStart as e:
        print(e, file=sys.stderr)
        return 1
