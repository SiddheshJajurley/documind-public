"""ADR-0077: `start` and `doctor`, against a stand-in for Docker."""

import json
import time

import pytest

from documind import launch


class Docker:
    """Answers the commands `launch` runs, and remembers them."""

    def __init__(self, **changes) -> None:
        self.on = True
        self.backup = 0
        self.image = True
        self.memory = 8 * 2**30
        self.users = [{"username": "a", "role": "admin", "disabled": False}]
        self.services = {
            name: {"Service": name, "State": "running", "Health": "healthy"}
            for name in ("db", "api", "worker", "caddy", "backup", "llm")
        }
        self.status = {
            "migration": "0010", "migration_wanted": "0010", "worker_alive": True,
            "worker_seen_seconds": 2.0, "waiting": 0, "failed": 0, "lost": 0, "admins": 1,
        }  # fmt: skip
        self.__dict__.update(changes)
        self.commands = []

    def __call__(self, command, stream=False):
        line = " ".join(command)
        self.commands.append(line)
        if "docker info" in line:
            return (0, str(self.memory)) if self.on else (1, "cannot connect")
        if "image inspect" in line:
            return (0 if self.image else 1), ""
        if "backup.sh once" in line:
            return self.backup, ""
        if " ps " in line:
            return 0, "\n".join(json.dumps(s) for s in self.services.values())
        if "user list" in line:
            return 0, json.dumps(self.users, indent=1)
        if "admin status" in line:
            return (0, json.dumps(self.status)) if self.status else (2, "invalid choice")
        return 0, ""

    def ran(self, part: str) -> bool:
        return any(part in c for c in self.commands)


@pytest.fixture
def root(tmp_path):
    (tmp_path / launch.COMPOSE_FILE).write_text("name: x\n")
    return tmp_path


def begin(root, docker, mode=None, build=False, ask=None):
    said = []
    code = launch.start(root, mode, build, docker, said.append, ask, lambda _s: None)
    return code, "\n".join(said)


def env(root) -> str:
    return (root / launch.ENV_FILE).read_text()


def test_a_new_installation_is_lite_with_its_own_secrets(root) -> None:
    code, said = begin(root, Docker())
    assert code == 0 and launch.URL in said
    lines = dict(x.split("=", 1) for x in env(root).splitlines() if "=" in x)
    assert lines["DOCUMIND_LLM_MODE"] == "off" and lines["DOCUMIND_LLM_SCALE"] == "0"
    assert len(lines["POSTGRES_PASSWORD"]) >= 32 and len(lines["DOCUMIND_API_KEY"]) >= 32
    assert lines["POSTGRES_PASSWORD"] not in said and lines["DOCUMIND_API_KEY"] not in said


def test_an_existing_installation_keeps_its_secrets_and_its_mode(root) -> None:
    (root / "var").mkdir()
    (root / launch.ENV_FILE).write_text("POSTGRES_PASSWORD=keep\n")  # made before modes: full
    (root / "var/models").mkdir()
    (root / launch.MODEL).write_bytes(b"model")
    assert begin(root, Docker())[0] == 0
    assert env(root) == "POSTGRES_PASSWORD=keep\n"
    begin(root, Docker(), mode="lite")
    assert "POSTGRES_PASSWORD=keep\n" in env(root) and launch.mode_of(env(root)) == "lite"
    begin(root, Docker(), mode="full")
    assert launch.mode_of(env(root)) == "full" and env(root).count("DOCUMIND_LLM_MODE") == 1


def test_full_without_the_model_says_what_to_do_and_starts_nothing(root) -> None:
    docker = Docker()
    with pytest.raises(launch.CannotStart, match="fetch_models.py"):
        begin(root, docker, mode="full")
    assert not docker.ran(" up ")


def test_docker_not_running_is_said_and_nothing_is_written(root) -> None:
    with pytest.raises(launch.CannotStart, match="Docker is not running"):
        begin(root, Docker(on=False))
    assert not (root / launch.ENV_FILE).exists()


def test_it_builds_only_when_asked_or_when_there_is_no_image(root) -> None:
    there, missing, asked = Docker(), Docker(image=False), Docker()
    begin(root, there)
    begin(root, missing)
    begin(root, asked, build=True)
    assert not there.ran("--build") and missing.ran("--build") and asked.ran("--build")


def test_an_upgrade_backs_up_first_and_stops_if_that_fails(root) -> None:
    docker = Docker()
    begin(root, docker, build=True)
    order = [i for i, c in enumerate(docker.commands) if "backup.sh once" in c or " up " in c]
    assert len(order) == 2 and "backup.sh once" in docker.commands[order[0]]
    broken = Docker(backup=1)
    with pytest.raises(launch.CannotStart, match="Nothing was changed"):
        begin(root, broken, build=True)
    assert not broken.ran(" up ")
    new = Docker(services={})  # a first start has nothing to back up
    with pytest.raises(launch.CannotStart, match="does not answer"):
        begin(root, new, build=True)
    assert new.ran(" up ") and not new.ran("backup.sh")


def test_the_first_admin_is_created_and_the_password_never_passes_through(root) -> None:
    docker = Docker(users=[])
    assert begin(root, docker, ask=lambda _q: "sid")[0] == 0
    assert docker.commands[-1].endswith(
        "exec api python -m documind admin user add sid --role admin"
    )
    nobody = Docker(users=[{"username": "a", "role": "admin", "disabled": True}])
    code, said = begin(root, nobody)  # no one to ask
    assert code == 1 and "No admin account" in said and not nobody.ran("user add")


def test_an_api_that_never_answers_points_to_doctor(root) -> None:
    docker = Docker()
    docker.services["api"]["Health"] = "starting"
    with pytest.raises(launch.CannotStart, match="doctor"):
        begin(root, docker)


def test_every_command_names_this_project_and_none_removes_anything(root) -> None:
    docker = Docker(users=[])
    begin(root, docker, build=True, ask=lambda _q: "sid")
    launch.doctor(root, docker)
    for line in docker.commands:
        assert line.startswith(
            ("docker info", "docker image inspect", "docker compose -p documind-prod ")
        )
        assert not {"down", "rm", "prune", "-v", "stop"} & set(line.split())


def problems(root, docker, now=None) -> dict[str, launch.Check]:
    return {c.name: c for c in launch.doctor(root, docker, now) if not c.ok}


@pytest.fixture
def installed(root):
    launch.create_env(root, "lite")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (root / "var/backups/LAST_OK").write_text(stamp)
    return root


def test_doctor_finds_nothing_wrong_when_all_is_well(installed) -> None:
    found = problems(installed, Docker())
    found.pop("Disk space", None)  # this computer's own
    assert found == {}


def test_doctor_names_each_problem_with_its_fix(installed) -> None:
    docker = Docker(memory=2 * 2**30)
    docker.services["worker"] = {"Service": "worker", "State": "restarting", "Health": ""}
    del docker.services["caddy"]
    docker.status |= {"worker_alive": False, "worker_seen_seconds": 900.0, "failed": 3}
    found = problems(installed, docker, now=time.time() + 40 * 3600)
    assert {"Memory for Docker", "Service worker", "Service caddy", "Worker", "Documents",
            "Backup"} <= set(found)  # fmt: skip
    assert all(c.fix for c in found.values())
    assert "requeue" in found["Documents"].fix


def test_doctor_stops_at_docker_and_at_missing_settings(root) -> None:
    assert [c.name for c in launch.doctor(root, Docker(on=False))] == ["Docker"]
    assert list(problems(root, Docker())) == ["Settings"]


def test_doctor_works_with_a_version_that_has_no_status_command(installed) -> None:
    assert "Inside DocuMind" in problems(installed, Docker(status=None))
