"""ADR-0064 against a real PostgreSQL (marker `db`): the supplier memory learns only what is
confirmed. Same database and setup as test_api_db.py (`documind_test`, skipped when the Compose
server on 127.0.0.1:55432 is not running)."""

import os
import uuid

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import text

from documind.storage import db, migrate
from documind.storage.models import Document, Extraction
from documind.suppliers import supplier_key

pytestmark = pytest.mark.db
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


def add(session, supplier, number, *, path, action, review_status=None, reviewed=None, kind=None):
    document = Document(sha256=uuid.uuid4().hex * 2, media_type="application/pdf", size_bytes=1)
    session.add(document)
    session.flush()
    result = {
        "fields": {
            "supplier_name": {"value": supplier},
            "document_number": {"value": number},
        },
        "source": {"path": path},
        "document_type": {"kind": kind or "invoice"},
    }
    session.add(
        Extraction(
            document_id=document.id,
            config_sha256="0" * 64,
            status="succeeded",
            action=action,
            result=result,
            review_status=review_status,
            reviewed=reviewed or {},
        )
    )
    return document.id


def test_the_memory_holds_approved_and_text_layer_documents_only(database) -> None:
    with db.session_scope(database) as session:
        session.execute(text("TRUNCATE review_events, extractions, documents"))
        add(session, "Morton Leach", "A-1", path="scan_ocr", action="human_review",
            review_status="approved")  # fmt: skip
        # The reviewer corrected the OCR's name: the correction is what is remembered.
        corrected = {"supplier_name": {"value": "Bailey Group"}}
        add(session, "Rhonda Cruz", "B-7", path="scan_ocr", action="human_review",
            review_status="approved", reviewed=corrected)  # fmt: skip
        add(session, "Fabrikam Ltd", "F-3", path="text_layer", action="accept")
        add(session, "Fabrikam Ltd", "CN-9", path="text_layer", action="accept", kind="credit_note")
        add(session, "Unreviewed Co", "U-1", path="scan_ocr", action="accept")
        add(session, "Pending Co", "P-1", path="scan_ocr", action="human_review",
            review_status="pending")  # fmt: skip
        excluded = add(session, "Self Ltd", "S-1", path="text_layer", action="accept")
    with db.session_scope(database) as session:
        memory = db.supplier_memory(session, exclude_document=excluded)
    assert memory.known(supplier_key("MORTON-LEACH"))
    assert memory.numbers(supplier_key("Morton Leach"), "invoice") == ("A-1",)
    assert memory.numbers(supplier_key("Fabrikam Ltd"), "invoice") == ("F-3",)
    assert memory.numbers(supplier_key("Fabrikam Ltd"), "credit_note") == ("CN-9",)
    assert memory.known(supplier_key("Bailey Group"))
    assert not memory.known(supplier_key("Rhonda Cruz"))
    assert memory.known(supplier_key("Fabrikam Ltd"))
    assert not memory.known(supplier_key("Unreviewed Co"))
    assert not memory.known(supplier_key("Pending Co"))
    assert not memory.known(supplier_key("Self Ltd"))
    assert len(memory) == 3
