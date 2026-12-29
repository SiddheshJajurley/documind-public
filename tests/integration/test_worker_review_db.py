"""Remediation R-02 (audit F-01), against a real PostgreSQL (marker `db`): a job that runs again
never replaces, blanks or re-versions an extraction a person has started reviewing.

Delivery is at-least-once: a worker can commit its result and die before the queue records the
job as done; the stalled-job retrier then runs it again. Before R-02 that second run rewrote
`result` under an approved review, with no version bump and no audit event."""

import os
import uuid
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.storage.blobs import BlobStore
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


@pytest.fixture
def client(config):
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=lambda _id: None)) as c:
        yield c


def processed(client, config, seed: int = 500) -> tuple[uuid.UUID, dict]:
    from documind.jobs.tasks import run_extraction

    body = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(seed).pdf)}).json()
    eid = uuid.UUID(body["id"])
    assert run_extraction(eid, config) == "succeeded"
    return eid, client.get(f"/v1/extractions/{eid}").json()


def row(config, eid: uuid.UUID) -> Extraction:
    with db.session_scope(config.database_url) as session:
        return session.get(Extraction, eid)


def a_different_reading(monkeypatch):
    """The pipeline now reads the supplier differently (a new model, a changed memory...)."""
    from documind.jobs import tasks

    real = tasks.process_all

    def changed(*args, **kwargs):
        results = real(*args, **kwargs)
        first = results[0]
        supplier = replace(first.extraction.fields["supplier_name"], value="Someone Else Ltd")
        fields = first.extraction.fields | {"supplier_name": supplier}
        return [replace(first, extraction=replace(first.extraction, fields=fields)), *results[1:]]

    monkeypatch.setattr(tasks, "process_all", changed)


def test_a_job_that_comes_back_leaves_an_approved_extraction_untouched(
    client, config, monkeypatch
) -> None:
    from documind.jobs.tasks import run_extraction

    eid, body = processed(client, config)
    client.patch(
        f"/v1/extractions/{eid}/fields/supplier_name",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    approved = client.post(
        f"/v1/extractions/{eid}/approve", json={"expected_version": 2, "reviewer": "R"}
    )
    assert approved.status_code == 200, approved.text
    before = row(config, eid)
    events = client.get(f"/v1/extractions/{eid}/events").json()

    a_different_reading(monkeypatch)
    assert run_extraction(eid, config) == "reviewed"

    after = row(config, eid)
    assert after.result == before.result
    assert after.result["fields"]["supplier_name"]["value"] != "Someone Else Ltd"
    assert (after.status, after.review_status, after.version) == ("succeeded", "approved", 3)
    assert after.attempts == before.attempts  # not even started again
    assert client.get(f"/v1/extractions/{eid}/events").json() == events


def test_a_job_that_comes_back_leaves_a_review_in_progress_untouched(
    client, config, monkeypatch
) -> None:
    from documind.jobs.tasks import run_extraction

    eid, body = processed(client, config, seed=501)
    confirmed = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    assert confirmed.status_code == 200 and row(config, eid).review_status == "pending"
    before = row(config, eid)
    a_different_reading(monkeypatch)
    assert run_extraction(eid, config) == "reviewed"
    after = row(config, eid)
    assert (after.result, after.version, after.status) == (before.result, 2, "succeeded")


def test_a_review_that_starts_while_the_job_runs_is_not_overwritten(
    client, config, monkeypatch
) -> None:
    """Defence in depth: `finish` itself refuses a reviewed row, and the page images it had just
    stored are taken back (ADR-0068)."""
    from documind.jobs import tasks

    body = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(502).pdf)}).json()
    eid = uuid.UUID(body["id"])
    real = tasks.process_all

    def review_starts_meanwhile(*args, **kwargs):
        results = real(*args, **kwargs)
        with db.session_scope(config.database_url) as session:  # as if a person began
            session.execute(
                text(
                    "UPDATE extractions SET status = 'succeeded', result = '{}'::jsonb,"
                    " review_status = 'pending' WHERE id = :id"
                ),
                {"id": eid},
            )
        return results

    monkeypatch.setattr(tasks, "process_all", review_starts_meanwhile)
    assert tasks.run_extraction(eid, config) == "reviewed"
    after = row(config, eid)
    assert after.result == {} and after.review_status == "pending"
    assert after.page_image_sha256 is None
    assert list(BlobStore(config.blob_dir).iter_hashes()) == [
        db_sha(config, eid)
    ]  # only the original: the page image went back


def db_sha(config, eid: uuid.UUID) -> str:
    with db.session_scope(config.database_url) as session:
        return session.get(Extraction, eid).document.sha256


def test_reading_an_unreviewed_extraction_again_gives_a_new_version(
    client, config, monkeypatch
) -> None:
    """A page opened on the first reading must not confirm values of the second: the version
    moves, so its write gets 409 and the reviewer reloads."""
    from documind.jobs.tasks import run_extraction

    eid, body = processed(client, config, seed=503)
    assert body["version"] == 1
    a_different_reading(monkeypatch)
    assert run_extraction(eid, config) == "succeeded"
    again = row(config, eid)
    assert again.version == 2
    assert again.result["fields"]["supplier_name"]["value"] == "Someone Else Ltd"
    stale = client.patch(
        f"/v1/extractions/{eid}/fields/supplier_name",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    assert stale.status_code == 409


def test_a_reviewed_part_is_not_overwritten_by_save_part(client, config) -> None:
    eid, _ = processed(client, config, seed=504)
    first = row(config, eid)
    part = db_session_save_part(config, first, result={"fields": {}, "n": 1})
    with db.session_scope(config.database_url) as session:
        session.execute(
            text("UPDATE extractions SET review_status = 'pending' WHERE id = :id"), {"id": part}
        )
    assert db_session_save_part(config, first, result={"fields": {}, "n": 2}) is None
    kept = row(config, part)
    assert kept.result == {"fields": {}, "n": 1} and kept.version == 1


def db_session_save_part(config, first: Extraction, result: dict):
    with db.session_scope(config.database_url) as session:
        return db.save_part(session, first, 1, 2, 2, 2, "human_review", result, None)


def test_the_database_refuses_a_reviewed_row_without_a_result(client, config) -> None:
    eid, _ = processed(client, config, seed=505)
    client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    with pytest.raises(IntegrityError, match="ck_extraction_reviewed_has_result"):
        with db.session_scope(config.database_url) as session:
            session.execute(
                text("UPDATE extractions SET status = 'failed', result = NULL WHERE id = :id"),
                {"id": eid},
            )


# --- ADR-0075: stuck and failed work can be run again (audit F-13) ------------------------------


def uploaded(client, seed: int) -> uuid.UUID:
    pdf = make_invoice(seed).pdf
    return uuid.UUID(client.post("/v1/documents", files={"file": ("a.pdf", pdf)}).json()["id"])


def queue_tables(database_url: str) -> None:
    """The queue's schema in the test database (`job_app` is bound to the configured one)."""
    import procrastinate

    if migrate.queue_schema_present(database_url):
        return
    conninfo = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    app = procrastinate.App(connector=procrastinate.SyncPsycopgConnector(conninfo=conninfo))
    with app.open():
        app.schema_manager.apply_schema()


def set_row(config, eid: uuid.UUID, assignments: str) -> None:
    with db.session_scope(config.database_url) as session:
        session.execute(text(f"UPDATE extractions SET {assignments} WHERE id = :id"), {"id": eid})


def test_an_error_while_storing_ends_failed_and_requeue_runs_it_again(
    client, config, monkeypatch
) -> None:
    from documind.jobs.tasks import requeue, run_extraction

    eid = uploaded(client, 510)

    def full(self, data):
        raise OSError("no space left on device")

    with monkeypatch.context() as m:
        m.setattr(BlobStore, "put_bytes", full)
        assert run_extraction(eid, config) == "failed"
        with pytest.raises(OSError):  # not the last try: the queue runs it again
            run_extraction(eid, config, final_try=False)
        assert row(config, eid).status == "queued"
        assert run_extraction(eid, config) == "failed"
    failed = row(config, eid)
    assert (failed.status, failed.error_code, failed.attempts) == ("failed", "OSError", 3)

    deferred = []
    assert requeue(config, [eid], deferred.append) == {"queued": [str(eid)], "skipped": {}}
    waiting = row(config, eid)
    assert deferred == [eid]
    assert (waiting.status, waiting.error_code, waiting.attempts) == ("queued", None, 0)
    assert run_extraction(eid, config) == "succeeded"


def test_requeue_leaves_finished_reviewed_rejected_and_unknown_alone(client, config) -> None:
    from documind.jobs.tasks import requeue

    done, _ = processed(client, config, seed=511)
    rejected, reviewed = uploaded(client, 512), processed(client, config, seed=513)[0]
    set_row(config, rejected, "status = 'rejected'")
    set_row(config, reviewed, "review_status = 'pending'")
    unknown, deferred = uuid.uuid4(), []
    report = requeue(config, [done, rejected, reviewed, unknown], deferred.append)
    assert deferred == [] and report["queued"] == []
    assert report["skipped"] == {
        str(done): "succeeded",
        str(rejected): "rejected",
        str(reviewed): "reviewed",
        str(unknown): "not_found",
    }
    assert requeue(config, None, deferred.append) == {"queued": [], "skipped": {}}


def test_a_lost_job_is_reported_and_requeued_but_a_waiting_one_is_not(client, config) -> None:
    from documind.jobs.tasks import requeue
    from documind.storage.lifecycle import fsck

    queue_tables(config.database_url)
    lost, waiting = uploaded(client, 514), uploaded(client, 515)
    for eid in (lost, waiting):
        set_row(config, eid, "created_at = now() - interval '1 hour'")
    with db.session_scope(config.database_url) as session:
        session.execute(text("DELETE FROM procrastinate_jobs"))
        session.execute(
            text(
                "INSERT INTO procrastinate_jobs (queue_name, task_name, args) VALUES"
                " ('extraction', 'process_document',"
                " jsonb_build_object('extraction_id', cast(:id AS text)))"
            ),
            {"id": str(waiting)},
        )
    try:
        report = fsck(config.database_url, BlobStore(config.blob_dir))
        assert report.problems == [{"kind": "lost_job", "extraction_id": str(lost)}]
        deferred = []
        assert requeue(config, None, deferred.append) == {
            "queued": [str(lost)],
            "skipped": {str(waiting): "job_waiting_or_running"},
        }
        assert deferred == [lost]
    finally:
        with db.session_scope(config.database_url) as session:
            session.execute(text("DELETE FROM procrastinate_jobs"))


def test_fixed_code_reads_an_uploaded_file_again(client, config, monkeypatch) -> None:
    """The point of the code hash: before, a second upload returned the old reading."""
    from documind import fingerprint

    pdf = {"file": ("a.pdf", make_invoice(516).pdf)}
    first = client.post("/v1/documents", files=pdf).json()
    assert client.post("/v1/documents", files=pdf).json()["deduplicated"] is True
    monkeypatch.setattr(fingerprint, "running_code", lambda: "a commit with a fix")
    again = client.post("/v1/documents", files=pdf).json()
    assert again["deduplicated"] is False and again["id"] != first["id"]
    assert again["document_id"] == first["document_id"]
