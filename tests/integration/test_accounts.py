"""Accounts, sessions and roles (Stage 6.4, docs/DEPLOYMENT_DESIGN.md, ADR-0042), against a real
PostgreSQL (marker `db`), with DOCUMIND_AUTH=accounts. Test users and passwords are made up here.
"""

import dataclasses
import datetime as dt
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import select, text, update

from documind import accounts
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.storage.models import LoginSession, ReviewEvent, User
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.db
ORIGIN = "https://testserver"
PASSWORD = "correct horse battery"  # a made-up test password
API_KEY = "test-key-for-programs"
# The same test database as test_api_db.py (never the stack's own `documind`).
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
# Another name lets a second checkout (a git worktree) test against its own database.
TEST_DATABASE = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test")
TEST_URL = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{TEST_DATABASE}"


@pytest.fixture(scope="module")
def database() -> str:
    try:
        with psycopg.connect(SERVER, autocommit=True, connect_timeout=3) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DATABASE,)
            ).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DATABASE)))
    except psycopg.OperationalError:
        pytest.skip("the Compose database on 127.0.0.1:55432 is not running")
    migrate.upgrade(TEST_URL)
    return TEST_URL


@pytest.fixture
def _config(database, tmp_path) -> AppConfig:
    with db.session_scope(database) as session:
        session.execute(text("TRUNCATE review_events, extractions, documents"))
    return AppConfig(
        database_url=database,
        blob_dir=tmp_path / "blobs",
        max_upload_bytes=200_000,
        extraction=ExtractionSettings(date_order="DMY"),
    )


@pytest.fixture
def accounts_config(_config):
    with db.session_scope(_config.database_url) as session:
        session.execute(text("TRUNCATE sessions, users CASCADE"))
    for name, role in (("alice", "admin"), ("bob", "reviewer")):
        accounts.add_user(_config.database_url, name, PASSWORD, role)
    return dataclasses.replace(
        _config, auth="accounts", public_origin=ORIGIN, api_key=API_KEY, cookie_secure=True
    )


def make_client(config) -> TestClient:
    from documind.api.app import create_app

    return TestClient(create_app(config, defer=lambda _id: None), base_url=ORIGIN)


def signed_in(config, username: str) -> TestClient:
    c = make_client(config)
    r = c.post(
        "/v1/session",
        json={"username": username, "password": PASSWORD},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 200, r.text
    return c


def write_headers() -> dict:
    return {"Origin": ORIGIN}


def processed(config, client) -> dict:
    from documind.jobs.tasks import run_extraction

    up = client.post(
        "/v1/documents", files={"file": ("a.pdf", make_invoice(100).pdf)}, headers=write_headers()
    )
    assert up.status_code == 202, up.text
    run_extraction(uuid.UUID(up.json()["id"]), config)
    return client.get(f"/v1/extractions/{up.json()['id']}").json()


def test_without_a_session_everything_refuses_but_sign_in(accounts_config) -> None:
    c = make_client(accounts_config)
    assert c.get("/v1/extractions").status_code == 401
    assert c.get("/metrics").status_code == 401
    page = c.get("/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login?next=/"
    assert c.get("/login").status_code == 200
    assert c.get("/healthz").status_code == 200
    css = c.get("/static/app.css")
    assert css.status_code == 200 and css.headers["cache-control"] == "no-cache"
    assert c.get("/login").headers["cache-control"] == "no-cache"


def test_sign_in_sets_a_strict_secure_cookie_and_sign_out_ends_it(accounts_config) -> None:
    c = signed_in(accounts_config, "Bob")  # usernames are not case sensitive
    who = c.get("/v1/session").json()
    assert who == {"auth": "accounts", "username": "bob", "role": "reviewer"}
    with db.session_scope(accounts_config.database_url) as session:
        stored = session.scalars(select(LoginSession.token_sha256)).all()
    token = c.cookies.get("documind_session")
    assert token not in stored and len(stored) == 1  # only a hash is kept
    assert c.delete("/v1/session", headers=write_headers()).status_code == 200
    assert c.get("/v1/session").status_code == 401


def test_the_cookie_flags(accounts_config) -> None:
    c = make_client(accounts_config)
    r = c.post(
        "/v1/session",
        json={"username": "bob", "password": PASSWORD},
        headers={"Origin": ORIGIN},
    )
    flags = r.headers["set-cookie"].lower()
    assert "httponly" in flags and "secure" in flags and "samesite=strict" in flags


def test_a_reviewer_reviews_under_their_account_and_cannot_delete(accounts_config) -> None:
    c = signed_in(accounts_config, "bob")
    x = processed(accounts_config, c)
    r = c.patch(
        f"/v1/extractions/{x['id']}/fields/supplier_name",
        json={"expected_version": x["version"], "confirm": True, "reviewer": "mallory"},
        headers=write_headers(),
    )
    assert r.status_code == 200, r.text
    with db.session_scope(accounts_config.database_url) as session:
        reviewers = session.scalars(select(ReviewEvent.reviewer)).all()
    assert reviewers == ["bob"]  # the typed name is ignored
    gone = c.delete(f"/v1/documents/{x['document_id']}", headers=write_headers())
    assert gone.status_code == 403


def test_an_admin_deletes_and_the_trail_names_the_account(accounts_config) -> None:
    c = signed_in(accounts_config, "alice")
    x = processed(accounts_config, c)
    r = c.delete(f"/v1/documents/{x['document_id']}?by=someone", headers=write_headers())
    assert r.status_code == 200, r.text
    with db.session_scope(accounts_config.database_url) as session:
        events = session.scalars(select(ReviewEvent)).all()
    assert [(e.action, e.reviewer) for e in events][-1][1] == "alice"


def test_a_write_from_another_origin_is_refused(accounts_config) -> None:
    c = signed_in(accounts_config, "bob")
    x = processed(accounts_config, c)
    body = {"expected_version": x["version"], "note": "fine"}
    for headers in ({"Origin": "https://evil.example"}, {}):
        r = c.post(f"/v1/extractions/{x['id']}/approve", json=body, headers=headers)
        assert r.status_code == 403 and r.json()["code"] == "cross_origin"
    login = make_client(accounts_config).post(
        "/v1/session",
        json={"username": "bob", "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert login.status_code == 403


def test_the_api_key_uploads_and_reads_but_never_reviews(accounts_config) -> None:
    c = make_client(accounts_config)
    key = {"X-API-Key": API_KEY}
    up = c.post("/v1/documents", files={"file": ("a.pdf", make_invoice(101).pdf)}, headers=key)
    assert up.status_code == 202
    assert c.get(f"/v1/extractions/{up.json()['id']}", headers=key).status_code == 200
    approve = c.post(
        f"/v1/extractions/{up.json()['id']}/approve",
        json={"expected_version": 1},
        headers=key | {"Origin": ORIGIN},
    )
    assert approve.status_code == 403
    eid = up.json()["id"]
    for method, path in (  # the verification writes (ADR-0072) are reviewers' too
        ("patch", f"/v1/extractions/{eid}/items/m1"),
        ("post", f"/v1/extractions/{eid}/items"),
        ("post", f"/v1/extractions/{eid}/discrepancies/x/resolve"),
    ):
        r = getattr(c, method)(path, json={"expected_version": 1}, headers=key | {"Origin": ORIGIN})
        assert r.status_code == 403, (method, path, r.status_code)
    assert c.get("/", headers=key, follow_redirects=False).status_code == 403
    wrong = c.get("/v1/extractions", headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401


def test_five_wrong_passwords_lock_the_account(accounts_config) -> None:
    c = make_client(accounts_config)

    def attempt(password: str) -> int:
        return c.post(
            "/v1/session",
            json={"username": "bob", "password": password},
            headers={"Origin": ORIGIN},
        ).status_code

    assert [attempt("wrong password!") for _ in range(5)] == [401] * 5
    assert attempt(PASSWORD) == 401  # locked: the right password is refused too
    unknown = c.post(
        "/v1/session",
        json={"username": "nobody", "password": PASSWORD},
        headers={"Origin": ORIGIN},
    )
    assert (
        unknown.json()["title"]
        == c.post(
            "/v1/session", json={"username": "bob", "password": "x"}, headers={"Origin": ORIGIN}
        ).json()["title"]
    )  # one answer for every failure
    with db.session_scope(accounts_config.database_url) as session:
        session.execute(
            update(User)
            .where(User.username == "bob")
            .values(locked_until=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1))
        )
    assert attempt(PASSWORD) == 200


def test_sessions_end_when_idle_disabled_or_password_changes(accounts_config) -> None:
    url = accounts_config.database_url
    c = signed_in(accounts_config, "bob")
    with db.session_scope(url) as session:
        session.execute(
            update(LoginSession).values(
                last_seen_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=31)
            )
        )
    assert c.get("/v1/session").status_code == 401  # idle too long
    c = signed_in(accounts_config, "bob")
    accounts.set_disabled(url, "bob")
    assert c.get("/v1/session").status_code == 401
    accounts.set_disabled(url, "bob", False)
    c = signed_in(accounts_config, "bob")
    accounts.set_password(url, "bob", "another long password")
    assert c.get("/v1/session").status_code == 401


def test_password_and_username_rules(accounts_config) -> None:
    url = accounts_config.database_url
    with pytest.raises(accounts.AccountError, match="12 characters"):
        accounts.add_user(url, "carol", "short", "reviewer")
    with pytest.raises(accounts.AccountError, match="exists"):
        accounts.add_user(url, "ALICE", PASSWORD, "reviewer")
    with pytest.raises(accounts.AccountError, match="username"):
        accounts.add_user(url, "bad name!", PASSWORD, "reviewer")
    with db.session_scope(url) as session:
        hashes = session.scalars(select(User.password_hash)).all()
    assert all(h.startswith("$argon2id$") and PASSWORD not in h for h in hashes)


def test_development_mode_is_unchanged(_config) -> None:  # noqa: F811
    c = make_client(_config)
    assert c.get("/v1/session").json() == {"auth": "off", "username": None, "role": None}
    assert c.get("/v1/extractions").status_code == 200


# --- ADR-0070: sessions refused on the server, not only forgotten by the browser ---------


def test_a_session_token_is_refused_after_sign_out_even_if_replayed(accounts_config) -> None:
    c = signed_in(accounts_config, "bob")
    token = c.cookies.get("documind_session")
    assert c.delete("/v1/session", headers=write_headers()).status_code == 200
    replay = make_client(accounts_config)
    replay.cookies.set("documind_session", token)
    assert replay.get("/v1/session").status_code == 401
    assert replay.get("/v1/extractions").status_code == 401


def test_a_forged_or_unknown_session_token_is_refused(accounts_config) -> None:
    c = make_client(accounts_config)
    c.cookies.set("documind_session", "not-a-real-session-token")
    assert c.get("/v1/extractions").status_code == 401
    assert c.get("/", follow_redirects=False).status_code == 303


def test_a_session_ends_at_its_absolute_limit_even_while_in_use(accounts_config) -> None:
    c = signed_in(accounts_config, "bob")
    with db.session_scope(accounts_config.database_url) as session:
        session.execute(
            update(LoginSession).values(
                expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1),
                last_seen_at=dt.datetime.now(dt.UTC),  # active a moment ago
            )
        )
    assert c.get("/v1/session").status_code == 401


def test_every_protected_route_refuses_an_anonymous_request(accounts_config) -> None:
    c = make_client(accounts_config)
    some = "00000000-0000-0000-0000-000000000000"
    calls = [
        ("get", "/v1/extractions"),
        ("get", f"/v1/extractions/{some}"),
        ("get", f"/v1/documents/{some}"),
        ("post", "/v1/documents"),
        ("delete", f"/v1/documents/{some}"),
        ("patch", f"/v1/extractions/{some}/fields/total"),
        ("patch", f"/v1/extractions/{some}/items/m1"),
        ("post", f"/v1/extractions/{some}/items"),
        ("post", f"/v1/extractions/{some}/discrepancies/x/resolve"),
        ("get", "/v1/session"),
        ("get", "/metrics"),
    ]
    for method, path in calls:
        response = getattr(c, method)(path, headers=write_headers())
        assert response.status_code == 401, (method, path, response.status_code)
