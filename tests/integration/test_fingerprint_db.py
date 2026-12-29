"""ADR-0069 against a real PostgreSQL (marker `db`): the fingerprint keys extractions, is stored
with them, and rows from before it stay readable. Same database and setup as test_api_db.py."""

import logging
import os
import uuid
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import inspect, text

from documind import fingerprint as fp
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.storage.models import Extraction
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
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
def config(database, tmp_path) -> AppConfig:
    with db.session_scope(database) as session:
        session.execute(text("TRUNCATE review_events, extractions, documents"))
    return AppConfig(
        database_url=database,
        blob_dir=tmp_path / "blobs",
        max_upload_bytes=500_000,
        extraction=ExtractionSettings(date_order="DMY"),
    )


def upload(config: AppConfig, data: bytes) -> dict:
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=lambda _id: None)) as client:
        response = client.post("/v1/documents", files={"file": ("a.pdf", data)})
    assert response.status_code == 202, response.text
    return response.json()


def stored(config: AppConfig, extraction_id: str) -> Extraction:
    with db.session_scope(config.database_url) as session:
        return session.get(Extraction, uuid.UUID(extraction_id))


def test_the_migration_adds_the_column_and_takes_it_away(database) -> None:
    def columns() -> set[str]:
        return {c["name"] for c in inspect(db.engine_for(database)).get_columns("extractions")}

    assert "fingerprint" in columns()
    migrate.downgrade(database, "0005")
    assert "fingerprint" not in columns()
    migrate.upgrade(database)
    assert "fingerprint" in columns()


def test_an_upload_stores_the_record_its_key_is_the_hash_of(config) -> None:
    body = upload(config, make_invoice(400).pdf)
    row = stored(config, body["id"])
    assert row.fingerprint == config.fingerprint()
    assert row.config_sha256 == fp.fingerprint_sha256(row.fingerprint)


def test_the_same_setup_reuses_and_new_tagger_weights_do_not(config, tmp_path) -> None:
    folder = tmp_path / "lilt"
    folder.mkdir()
    (folder / "model.onnx").write_bytes(b"weights-1")
    tagged = replace(
        config,
        extraction=replace(config.extraction, tagger_path=str(folder), tagger_mode="fill"),
    )
    pdf = make_invoice(401).pdf
    first = upload(tagged, pdf)
    again = upload(tagged, pdf)
    assert again["deduplicated"] and again["id"] == first["id"]
    (folder / "model.onnx").write_bytes(b"weights-2, retrained")
    retrained = upload(tagged, pdf)
    assert not retrained["deduplicated"] and retrained["id"] != first["id"]
    assert retrained["document_id"] == first["document_id"]  # the same file, a new extraction


def test_rows_from_before_the_fingerprint_stay_readable(config) -> None:
    from documind.api.app import create_app

    body = upload(config, make_invoice(402).pdf)
    with db.session_scope(config.database_url) as session:  # as written before ADR-0069
        session.execute(
            text("UPDATE extractions SET fingerprint = NULL, config_sha256 = :old WHERE id = :id"),
            {"old": "a" * 64, "id": body["id"]},
        )
    with TestClient(create_app(config, defer=lambda _id: None)) as client:
        read = client.get(f"/v1/extractions/{body['id']}")
        assert read.status_code == 200 and read.json()["config_sha256"] == "a" * 64
        again = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(402).pdf)})
    # An old row cannot be told apart from another setup: the upload is processed again.
    assert not again.json()["deduplicated"]


def test_the_worker_stores_its_own_record_and_reports_a_difference(
    config, monkeypatch, caplog
) -> None:
    from documind.jobs import tasks

    body = upload(config, make_invoice(403).pdf)
    real = AppConfig.fingerprint

    def changed_since(self) -> dict:  # e.g. a learned file replaced between upload and job
        return real(self) | {"pipeline": {"changed": "since the upload"}}

    monkeypatch.setattr(AppConfig, "fingerprint", changed_since)
    with caplog.at_level(logging.WARNING, logger="documind.jobs.tasks"):
        assert tasks.run_extraction(uuid.UUID(body["id"]), config) == "succeeded"
    row = stored(config, body["id"])
    assert row.fingerprint["pipeline"] == {"changed": "since the upload"}
    assert any("fingerprint differs" in r.message for r in caplog.records)
