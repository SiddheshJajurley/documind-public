"""ADR-0070: an authentication configuration DocuMind cannot honour stops start-up."""

import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import pytest

from documind.config import AppConfig, ConfigError
from documind.extraction.extract import ExtractionSettings

KEY = "k" * 43  # as long as scripts/init_prod.py makes them
PROD_DB = "postgresql+psycopg://documind:a-long-generated-password@db:5432/documind"


def config(**kw) -> AppConfig:
    base = {
        "database_url": "postgresql+psycopg://documind:documind@127.0.0.1:55432/documind",
        "blob_dir": Path("var/blobs"),
        "max_upload_bytes": 1000,
        "extraction": ExtractionSettings(),
    }
    return AppConfig(**(base | kw))


def production(**kw) -> AppConfig:
    return config(
        **{
            "environment": "production",
            "auth": "accounts",
            "public_origin": "https://documind.localhost:8443",
            "database_url": PROD_DB,
            "api_key": KEY,
        }
        | kw
    )


def test_the_supported_configurations_start() -> None:
    assert config().auth == "off"  # development, as before
    assert config(auth="accounts", public_origin="http://127.0.0.1:8077").auth == "accounts"
    assert production().environment == "production"
    assert production(api_key=None).api_key is None  # programs need no key to exist


@pytest.mark.parametrize("auth", ["account", "Accounts", " accounts", "on", "true", ""])
def test_an_unknown_auth_mode_is_refused_not_treated_as_off(auth) -> None:
    with pytest.raises(ConfigError, match="DOCUMIND_AUTH"):
        config(auth=auth, public_origin="https://x")


def test_an_unknown_environment_is_refused() -> None:
    with pytest.raises(ConfigError, match="DOCUMIND_ENV"):
        config(environment="prod")


def test_accounts_need_the_public_origin() -> None:
    with pytest.raises(ConfigError, match="DOCUMIND_PUBLIC_ORIGIN"):
        config(auth="accounts")
    with pytest.raises(ConfigError, match="http"):
        config(auth="accounts", public_origin="documind.localhost:8443")


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"auth": "off"}, "DOCUMIND_AUTH must be 'accounts'"),
        ({"public_origin": "http://documind.localhost:8443"}, "https://"),
        ({"cookie_secure": False}, "DOCUMIND_COOKIE_SECURE"),
        ({"database_url": config().database_url}, "development password"),
        ({"api_key": "short"}, "DOCUMIND_API_KEY"),
    ],
)
def test_production_refuses_anything_less_safe(change, complaint) -> None:
    with pytest.raises(ConfigError, match=complaint):
        production(**change)


def test_a_change_made_later_is_checked_too() -> None:
    with pytest.raises(ConfigError):
        dataclasses.replace(production(), auth="account")


def test_the_api_refuses_a_config_that_was_forced_past_the_check() -> None:
    from documind.api.app import create_app

    forced = config()
    object.__setattr__(forced, "auth", "account")  # how else could one get past __post_init__
    with pytest.raises(ConfigError, match="DOCUMIND_AUTH"):
        create_app(forced, defer=lambda _id: None)


def test_from_env_reads_the_variables(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMIND_AUTH", "account")
    with pytest.raises(ConfigError, match="'account'"):
        AppConfig.from_env()
    monkeypatch.setenv("DOCUMIND_AUTH", "accounts")
    monkeypatch.setenv("DOCUMIND_PUBLIC_ORIGIN", "https://documind.localhost:8443/")
    monkeypatch.setenv("DOCUMIND_ENV", "production")
    monkeypatch.setenv("DOCUMIND_DATABASE_URL", PROD_DB)
    monkeypatch.setenv("DOCUMIND_API_KEY", KEY)
    loaded = AppConfig.from_env()
    assert loaded.environment == "production" and loaded.public_origin.endswith(":8443")


def test_the_worker_does_not_start_with_a_mistyped_auth_mode() -> None:
    """The worker reads its configuration when its module loads: the same check applies."""
    env = os.environ | {"DOCUMIND_AUTH": "account", "PYTHONPATH": os.pathsep.join(sys.path)}
    started = subprocess.run(
        [sys.executable, "-c", "import documind.jobs.tasks"],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert started.returncode != 0
    assert "ConfigError" in started.stderr and "DOCUMIND_AUTH" in started.stderr
