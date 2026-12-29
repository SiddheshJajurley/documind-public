"""ADR-0077 against a real PostgreSQL (marker `db`): what reviews teach, and `admin status`."""

import datetime as dt
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text

from documind import learning
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.storage.blobs import BlobStore
from documind.storage.lifecycle import status
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
TEST_DATABASE = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test")
TEST_URL = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{TEST_DATABASE}"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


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
        extraction=SETTINGS,
    )


@pytest.fixture
def client(config):
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=lambda _id: None)) as c:
        yield c


def processed(client, config, seed: int) -> str:
    from documind.jobs.tasks import run_extraction

    pdf = make_invoice(seed).pdf
    eid = client.post("/v1/documents", files={"file": ("a.pdf", pdf)}).json()["id"]
    assert run_extraction(uuid.UUID(eid), config) == "succeeded"
    return eid


def approve(client, eid: str, supplier: str | None = None) -> None:
    edit = {"value": supplier} if supplier else {"confirm": True}
    r = client.patch(f"/v1/extractions/{eid}/fields/supplier_name",
                     json=edit | {"expected_version": 1, "reviewer": "R"})  # fmt: skip
    assert r.status_code == 200, r.text
    r = client.post(f"/v1/extractions/{eid}/approve", json={"expected_version": 2, "reviewer": "R"})
    assert r.status_code == 200, r.text


def test_corrections_become_a_report_and_a_benchmark_that_runs(client, config, tmp_path) -> None:
    from documind.evaluation.harness import run_manifest

    kept, corrected, open_ = (processed(client, config, seed) for seed in (700, 701, 702))
    approve(client, kept)
    approve(client, corrected, supplier="The Right Name Ltd")

    report = learning.report(config.database_url)
    assert report["approved"] == 2 and report["approved_with_changes"] == 1
    assert report["fields"]["supplier_name"] | {"right_share": 0} == {
        "right": 1, "wrong": 1, "missed": 0, "right_share": 0,
    }  # fmt: skip
    assert next(iter(report["fields"])) == "supplier_name"  # the weakest field first
    assert report["fields"]["total"]["right_share"] == 1.0
    assert report["accepted_automatically"] == 2 and report["accepted_but_a_person_changed_it"] == 1

    out = tmp_path / "bench"
    made = learning.export_benchmark(config.database_url, BlobStore(config.blob_dir), out)
    assert made["dev"] + made["test"] == 2 and made["left_out_not_fully_approved"] == 0
    wrong = 0
    for split in ("dev", "test"):
        manifest = out / "eval" / "manifests" / f"{split}.jsonl"
        if manifest.read_text():
            result = run_manifest(manifest, SETTINGS, final=True, workers=1, isolate=False)
            wrong += sum(o.field == "supplier_name" for d in result.docs for o in d.wrong)
    assert wrong == 1  # the machine still reads the name the person corrected


def test_a_supplier_is_always_in_the_same_split() -> None:
    groups = [f"supplier {n}" for n in range(400)]
    splits = [learning.split_of(g) for g in groups]
    assert splits == [learning.split_of(g) for g in groups]
    assert 0.2 < splits.count("test") / len(splits) < 0.4


def test_status_counts_what_needs_attention(client, config) -> None:
    now = status(config.database_url)
    assert now["migration"] == now["migration_wanted"]
    assert (now["waiting"], now["failed"], now["lost"]) == (0, 0, 0)
    for seed in (703, 704):
        client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(seed).pdf)})
    with db.session_scope(config.database_url) as session:
        session.execute(text("UPDATE extractions SET created_at = now() - interval '1 hour'"))
    after = status(config.database_url)
    assert (after["waiting"], after["lost"]) == (2, 2)
    assert after["worker_alive"] is False
