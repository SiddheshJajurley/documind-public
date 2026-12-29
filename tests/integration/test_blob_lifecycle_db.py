"""Blob lifecycle under concurrency (marker `db`; ADR-0068): no committed row may point to a
missing file, and no referenced file may be deleted.

The races are staged at the exact point each one needs, with a second thread and its own
database connection (as a second process or container would have). A staged competitor gets
WAIT seconds: without coordination it finishes inside that time and the race happens; with the
per-content lock it must wait until the first operation commits, and the outcome is correct.

Same database and setup as test_api_db.py (`documind_test`, skipped when the Compose server on
127.0.0.1:55432 is not running).
"""

import hashlib
import io
import os
import threading
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import select, text

from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, lifecycle, migrate
from documind.storage.blobs import BlobStore
from documind.storage.models import Document, Extraction
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
# Another name lets a second checkout (a git worktree) test against its own database.
TEST_DATABASE = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test")
TEST_URL = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{TEST_DATABASE}"
WAIT = 3.0  # seconds a staged competitor gets to finish before the first operation goes on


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
def blobs(config) -> BlobStore:
    return BlobStore(config.blob_dir)


def upload(config: AppConfig, data: bytes, name: str = "a.pdf") -> dict:
    """The real upload endpoint, on an app of its own (safe to call from another thread)."""
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=lambda _id: None)) as client:
        response = client.post("/v1/documents", files={"file": (name, data)})
    assert response.status_code == 202, response.text
    return response.json()


def broken_references(config: AppConfig, blobs: BlobStore) -> list[str]:
    """Rows whose file is missing: what must never happen."""
    with db.session_scope(config.database_url) as session:
        originals = set(session.scalars(select(Document.sha256)))
        pages = set(
            session.scalars(
                select(Extraction.page_image_sha256).where(
                    Extraction.page_image_sha256.is_not(None)
                )
            )
        )
    return sorted(sha for sha in originals | pages if not blobs.exists(sha))


def staged(target, *args) -> tuple[threading.Thread, list]:
    """`target(*args)` in a thread, started now; its result or exception lands in the list."""
    out: list = []

    def run() -> None:
        try:
            out.append(target(*args))
        except BaseException as e:  # noqa: BLE001 - handed to the test, which re-raises it
            out.append(e)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, out


def finished(thread: threading.Thread, out: list):
    thread.join(timeout=60)
    assert not thread.is_alive(), "the staged operation never finished (deadlock?)"
    if isinstance(out[0], BaseException):
        raise out[0]
    return out[0]


def png(seed: int) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (seed % 256, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_an_upload_racing_a_deletion_of_the_same_file_keeps_its_file(
    config, blobs, monkeypatch
) -> None:
    """The brief's scenario: delete commits; the same bytes are uploaded again; delete then
    removes the file the new row points to."""
    pdf = make_invoice(300).pdf
    first = upload(config, pdf)
    sha = hashlib.sha256(pdf).hexdigest()
    real_delete = BlobStore.delete
    raced: list = []

    def delete_after_a_reupload(self, digest: str) -> None:
        if digest == sha and not raced:
            raced.append(staged(upload, config, pdf))
            raced[0][0].join(timeout=WAIT)  # unprotected, the upload completes in here
        real_delete(self, digest)

    monkeypatch.setattr(BlobStore, "delete", delete_after_a_reupload)
    deleted = lifecycle.delete_document(
        config.database_url, blobs, uuid.UUID(first["document_id"]), "R"
    )
    second = finished(*raced[0])
    assert deleted is not None
    assert second["document_id"] != first["document_id"]  # a new document, the same bytes
    assert broken_references(config, blobs) == []
    assert blobs.exists(sha)


def test_fsck_repair_never_deletes_a_file_an_upload_is_committing(
    config, blobs, monkeypatch
) -> None:
    """The upload has written the file but not yet committed its row: to fsck it looks like an
    orphan. Repairing it must wait for the upload, see the row, and keep the file."""
    pdf = make_invoice(301).pdf
    real = db.get_or_create_document
    repairs: list = []

    def create_row_after_an_fsck(*args, **kwargs):
        if not repairs:
            repairs.append(staged(lifecycle.fsck, config.database_url, blobs, True))
            repairs[0][0].join(timeout=WAIT)  # unprotected, the repair deletes the file in here
        return real(*args, **kwargs)

    monkeypatch.setattr(db, "get_or_create_document", create_row_after_an_fsck)
    uploaded = upload(config, pdf)
    report = finished(*repairs[0])
    assert broken_references(config, blobs) == []
    assert blobs.exists(hashlib.sha256(pdf).hexdigest())
    assert uploaded["document_id"]
    assert not [p for p in report.repaired if p["kind"] == "orphan_blob"]


def test_fsck_repair_never_deletes_a_page_image_the_worker_is_committing(
    config, blobs, monkeypatch
) -> None:
    """The worker stores the page image, then commits the result that points to it."""
    from documind.jobs import tasks

    body = upload(config, make_invoice(302).pdf)
    real = db.finish
    repairs: list = []

    def finish_after_an_fsck(*args, **kwargs):
        if not repairs:
            repairs.append(staged(lifecycle.fsck, config.database_url, blobs, True))
            repairs[0][0].join(timeout=WAIT)
        return real(*args, **kwargs)

    monkeypatch.setattr(db, "finish", finish_after_an_fsck)
    assert tasks.run_extraction(uuid.UUID(body["id"]), config) == "succeeded"
    finished(*repairs[0])
    assert broken_references(config, blobs) == []
    with db.session_scope(config.database_url) as session:
        page = session.get(Extraction, uuid.UUID(body["id"])).page_image_sha256
    assert page and blobs.exists(page)


def test_a_file_another_row_still_uses_is_never_deleted(config, blobs) -> None:
    """Content is shared by hash: a PNG uploaded as a document can have the same bytes as
    another extraction's page image. Deleting the document must keep that file."""
    image = png(7)
    shared = upload(config, image, "photo.png")
    other = upload(config, make_invoice(303).pdf)
    sha = hashlib.sha256(image).hexdigest()
    with db.session_scope(config.database_url) as session:
        session.execute(
            text("UPDATE extractions SET page_image_sha256 = :sha WHERE id = :id"),
            {"sha": sha, "id": other["id"]},
        )
    deleted = lifecycle.delete_document(
        config.database_url, blobs, uuid.UUID(shared["document_id"]), "R"
    )
    assert deleted is not None and deleted.blobs == 0
    assert blobs.exists(sha)
    assert broken_references(config, blobs) == []


def test_deleting_one_of_two_documents_sharing_a_page_image_keeps_it(config, blobs) -> None:
    first = upload(config, make_invoice(304).pdf)
    second = upload(config, make_invoice(305).pdf)
    page = blobs.put_bytes(png(9))
    with db.session_scope(config.database_url) as session:
        session.execute(
            text("UPDATE extractions SET page_image_sha256 = :sha WHERE id IN (:a, :b)"),
            {"sha": page, "a": first["id"], "b": second["id"]},
        )
    lifecycle.delete_document(config.database_url, blobs, uuid.UUID(first["document_id"]), "R")
    assert blobs.exists(page) and broken_references(config, blobs) == []
    lifecycle.delete_document(config.database_url, blobs, uuid.UUID(second["document_id"]), "R")
    assert not blobs.exists(page)
    assert lifecycle.fsck(config.database_url, blobs).clean


def test_a_failed_transaction_after_the_file_is_written_leaves_only_an_orphan(
    config, blobs, monkeypatch
) -> None:
    from documind.api.app import create_app

    pdf = make_invoice(306).pdf

    def fail(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db, "get_or_create_extraction", fail)
    with TestClient(create_app(config, defer=lambda _id: None), raise_server_exceptions=False) as c:
        assert c.post("/v1/documents", files={"file": ("a.pdf", pdf)}).status_code == 500
    sha = hashlib.sha256(pdf).hexdigest()
    with db.session_scope(config.database_url) as session:
        assert session.scalar(select(Document.id).where(Document.sha256 == sha)) is None
    assert broken_references(config, blobs) == []
    report = lifecycle.fsck(config.database_url, blobs, repair=True)
    assert [p["sha256"] for p in report.repaired if p["kind"] == "orphan_blob"] == [sha]
    assert not blobs.exists(sha) and lifecycle.fsck(config.database_url, blobs).clean


def test_a_file_that_cannot_be_deleted_does_not_undo_the_deletion(
    config, blobs, monkeypatch
) -> None:
    """The rows are gone (the user's request is honoured); the file is reported and logged, and
    fsck removes it once the store allows it."""
    body = upload(config, make_invoice(307).pdf)
    real_delete = BlobStore.delete

    def refuse(self, digest: str) -> None:
        raise PermissionError("read-only store")

    monkeypatch.setattr(BlobStore, "delete", refuse)
    deleted = lifecycle.delete_document(
        config.database_url, blobs, uuid.UUID(body["document_id"]), "R"
    )
    assert deleted is not None and deleted.blobs == 0 and deleted.blobs_failed == 1
    with db.session_scope(config.database_url) as session:
        assert session.get(Document, uuid.UUID(body["document_id"])) is None
    monkeypatch.setattr(BlobStore, "delete", real_delete)
    report = lifecycle.fsck(config.database_url, blobs, repair=True)
    assert [p["kind"] for p in report.repaired] == ["orphan_blob"]
    assert lifecycle.fsck(config.database_url, blobs).clean


def test_deleting_twice_is_harmless(config, blobs) -> None:
    body = upload(config, make_invoice(308).pdf)
    document_id = uuid.UUID(body["document_id"])
    assert lifecycle.delete_document(config.database_url, blobs, document_id, "R") is not None
    assert lifecycle.delete_document(config.database_url, blobs, document_id, "R") is None
    assert lifecycle.fsck(config.database_url, blobs).clean


def test_a_crash_between_the_commit_and_the_file_removal_is_repaired_by_fsck(
    config, blobs, monkeypatch
) -> None:
    body = upload(config, make_invoice(309).pdf)

    def crash(self, digest: str) -> None:
        raise SystemExit("killed")

    monkeypatch.setattr(BlobStore, "delete", crash)
    with pytest.raises(SystemExit):
        lifecycle.delete_document(config.database_url, blobs, uuid.UUID(body["document_id"]), "R")
    monkeypatch.undo()
    assert broken_references(config, blobs) == []  # the rows went first: nothing dangles
    report = lifecycle.fsck(config.database_url, blobs, repair=True)
    assert [p["kind"] for p in report.repaired] == ["orphan_blob"]
    assert lifecycle.fsck(config.database_url, blobs).clean
