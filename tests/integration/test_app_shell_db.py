"""The read-only endpoints behind the application shell (design-system/pages/dashboard.md,
document-list.md), against PostgreSQL (marker `db`): GET /v1/overview, the list filters and
pagination, GET /v1/events, and the original-file download.

Rows are inserted as the worker stores them (a crafted `result`), so the figures are exact and
no OCR engine is needed. Uses its own database (default `documind_test`, or
DOCUMIND_TEST_DATABASE).
"""

import dataclasses
import datetime as dt
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text

from documind import accounts, reporting
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.storage.models import Document, Extraction, ReviewEvent
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
TEST_DATABASE = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test")
TEST_URL = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{TEST_DATABASE}"
NOW = dt.datetime.now(dt.UTC)
TODAY = NOW.date()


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
        max_upload_bytes=200_000,
        extraction=ExtractionSettings(date_order="DMY"),
    )


@pytest.fixture
def client(config):
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=lambda _id: None)) as c:
        yield c


def _result(kind, total, currency=None, due=None, supplier="Acme", number="INV-1"):
    def field(value):
        return {
            "value": value,
            "status": "extracted" if value else "missing",
            "evidence": [],
            "review": {"reasons": [], "required": False},
        }

    return {
        "document_type": {"kind": kind},
        "fields": {
            "supplier_name": field(supplier),
            "document_number": field(number),
            "date": field("2026-01-02"),
            "due_date": field(due),
            "currency": field(currency),
            "total": field(total),
        },
        "line_items": [],
        "validation": [],
        "decision": {"action": "accept", "reasons": []},
    }


def _insert(
    database,
    name,
    result,
    *,
    action="accept",
    review_status=None,
    status="succeeded",
    created=None,
    reviewed=None,
    part=0,
    document=None,
):
    """One document (or another reading of `document`) with one extraction."""
    with db.session_scope(database) as session:
        if document is None:
            document = Document(
                sha256=uuid.uuid4().hex * 2,
                media_type="application/pdf",
                size_bytes=10,
                original_name=name,
            )
            session.add(document)
            session.flush()
        extraction = Extraction(
            document_id=document.id,
            config_sha256=uuid.uuid4().hex * 2,
            status=status,
            action=action if status == "succeeded" else None,
            result=result,
            review_status=review_status,
            reviewed=reviewed or {},
            part=part,
            created_at=created or NOW,
            finished_at=(created or NOW) if status == "succeeded" else None,
        )
        session.add(extraction)
        session.flush()
        return document, extraction.id


def test_overview_counts_latest_readings_and_never_mixes_currencies(client, database) -> None:
    doc, _old = _insert(
        database, "a.pdf", _result("invoice", "100.00", "EUR"), created=NOW - dt.timedelta(days=2)
    )
    # The same document read again: only this newer reading counts.
    _insert(database, "a.pdf", _result("invoice", "120.00", "EUR"), document=doc)
    _insert(database, "b.pdf", _result("invoice", "50.00", "EUR"), review_status="approved")
    _insert(database, "c.pdf", _result("invoice", "70.00", "GBP"), action="human_review")
    _insert(database, "d.pdf", _result("invoice", None, "EUR"), action="human_review")
    _insert(database, "e.pdf", _result("credit_note", "30.00", "EUR"))
    _insert(database, "f.jpg", _result("receipt", "9.99"))  # no currency printed
    _insert(database, "g.pdf", None, status="failed")
    # A correction replaces the machine's value in the totals.
    _insert(
        database,
        "h.pdf",
        _result("invoice", "10.00", "EUR"),
        review_status="pending",
        reviewed={"total": {"value": "11.00", "state": "corrected", "by": "R"}},
    )

    body = client.get("/v1/overview").json()
    assert body["documents"] == 8 and body["parts"] == 8
    assert body["states"] == {
        "accepted": 3,
        "approved": 1,
        "needs_review": 2,
        "failed": 1,
        "in_review": 1,
    }
    money = {(m["kind"], m["currency"], m["state"]): m for m in body["money"]}
    assert money[("invoice", "EUR", "accepted")]["sum"] == "120.00"  # not 220.00
    assert money[("invoice", "EUR", "approved")]["sum"] == "50.00"
    assert money[("invoice", "GBP", "needs_review")]["sum"] == "70.00"
    missing = money[("invoice", "EUR", "needs_review")]
    assert missing["count"] == 1 and missing["sum"] == "0.00" and missing["missing_total"] == 1
    assert money[("credit_note", "EUR", "accepted")]["sum"] == "30.00"
    assert money[("receipt", reporting.NO_CURRENCY, "accepted")]["sum"] == "9.99"
    assert money[("invoice", "EUR", "in_review")]["sum"] == "11.00"  # the reviewer's value
    assert body["daily"][-1] == {"date": TODAY.isoformat(), "added": 8}  # uploads, once each


def test_overview_due_dates_and_turnaround(client, database) -> None:
    past = (TODAY - dt.timedelta(days=3)).isoformat()
    soon = (TODAY + dt.timedelta(days=5)).isoformat()
    later = (TODAY + dt.timedelta(days=60)).isoformat()
    _insert(database, "late.pdf", _result("invoice", "1.00", "EUR", due=past))
    _insert(database, "soon.pdf", _result("invoice", "2.00", "EUR", due=soon))
    _insert(database, "later.pdf", _result("invoice", "3.00", "EUR", due=later))
    _insert(
        database, "gone.pdf", _result("invoice", "4.00", "EUR", due=past), review_status="rejected"
    )
    _insert(database, "r.jpg", _result("receipt", "5.00", due=past))  # receipts have no due date
    _, decided = _insert(
        database,
        "ok.pdf",
        _result("invoice", "6.00", "EUR"),
        review_status="approved",
        created=NOW - dt.timedelta(hours=10),
    )
    with db.session_scope(database) as session:
        session.add(
            ReviewEvent(
                extraction_id=decided,
                reviewer="R",
                action="approve",
                version=2,
                created_at=NOW - dt.timedelta(hours=6),
            )
        )

    body = client.get("/v1/overview").json()
    due = body["due_dates"]
    assert due["passed_count"] == 1 and due["passed"][0]["original_name"] == "late.pdf"
    assert due["upcoming_count"] == 1 and due["upcoming"][0]["due_date"] == soon
    assert body["turnaround"]["decided"] == 1 and body["turnaround"]["median_hours"] == 4.0


def test_list_filters_search_and_pages(client, database) -> None:
    doc, _ = _insert(
        database,
        "north.pdf",
        _result("invoice", "1.00", "EUR", supplier="Northwind"),
        action="human_review",
        created=NOW - dt.timedelta(minutes=5),
    )
    _insert(
        database,
        "north.pdf",
        _result("invoice", "1.00", "EUR", supplier="Northwind"),
        action="human_review",
        document=doc,
    )
    _insert(database, "100%_sure.pdf", _result("receipt", "2.00", number="R-7"))
    _insert(database, "c.pdf", _result("invoice", "3.00", "EUR"), review_status="approved")
    _insert(database, "d.pdf", _result("delivery_note", None))
    _insert(database, "e.pdf", _result(None, "4.00"))

    def listed(query):
        body = client.get(f"/v1/extractions?{query}").json()
        return body["total"], [e["original_name"] for e in body["extractions"]], body

    assert listed("")[0] == 6  # unchanged default: every reading
    assert listed("latest=true")[0] == 5  # one row per document part
    total, names, body = listed("latest=true&state=needs_review")
    assert (total, names) == (1, ["north.pdf"]) and body["extractions"][0][
        "state"
    ] == "needs_review"
    assert body["extractions"][0]["summary"]["supplier_name"] == "Northwind"
    assert listed("latest=true&kind=invoice")[0] == 2
    assert listed("latest=true&kind=other")[1] == ["e.pdf"]
    assert listed("latest=true&q=northwind")[1] == ["north.pdf"]  # supplier, any case
    assert listed("latest=true&q=R-7")[1] == ["100%_sure.pdf"]  # document number
    assert listed("latest=true&q=0%25")[1] == ["100%_sure.pdf"]  # % is literal, not a wildcard
    assert listed("latest=true&q=_")[1] == ["100%_sure.pdf"]
    assert listed("latest=true&state=approved,needs_review")[0] == 2
    first, second = listed("latest=true&limit=2")[1], listed("latest=true&limit=2&offset=2")[1]
    assert len(first) == len(second) == 2 and not set(first) & set(second)
    bad = client.get("/v1/extractions?state=paid")
    assert bad.status_code == 422 and bad.json()["code"] == "unknown_state"
    assert client.get("/v1/extractions?kind=bill").status_code == 422


def test_list_says_why_a_document_waits_until_a_person_answers(client, database) -> None:
    result = _result("invoice", "1.00", "EUR")
    result["decision"] = {
        "action": "human_review",
        "reasons": ["total:pen_mark", "date:uncertain_ocr", "line_items_unverified"],
    }
    _insert(database, "new.pdf", result, action="human_review")
    checked = {"total": {"value": "2.00", "state": "corrected"}}
    _insert(
        database,
        "begun.pdf",
        result,
        action="human_review",
        review_status="pending",
        reviewed=checked,
    )
    _insert(database, "broken.pdf", None, status="rejected")
    rows = client.get("/v1/extractions?latest=true").json()["extractions"]
    assert {e["original_name"]: e["reasons"] for e in rows} == {
        "new.pdf": ["total:pen_mark", "date:uncertain_ocr", "line_items_unverified"],
        "begun.pdf": ["date:uncertain_ocr", "line_items_unverified"],  # the total was answered
        "broken.pdf": [],
    }


def test_state_filters_agree_with_review_state(client, database) -> None:
    """Each SQL filter keeps exactly the rows reporting.review_state names that way."""
    cases = [
        ("queued", None, None),
        ("running", None, None),
        ("failed", None, None),
        ("rejected", None, None),
        ("succeeded", "accept", None),
        ("succeeded", None, None),
        ("succeeded", "human_review", None),
        ("succeeded", "retake_photo", None),
        ("succeeded", "human_review", "pending"),
        ("succeeded", "accept", "approved"),
        ("succeeded", "retake_photo", "rejected"),
    ]
    for k, (status, action, review) in enumerate(cases):
        _insert(
            database,
            f"{k}.pdf",
            _result("invoice", "1.00", "EUR") if status == "succeeded" else None,
            status=status,
            action=action,
            review_status=review,
        )
    rows = client.get("/v1/extractions?limit=200").json()["extractions"]
    for state in (
        "processing",
        "failed",
        "approved",
        "rejected",
        "in_review",
        "needs_review",
        "retake",
        "accepted",
    ):
        expected = sorted(e["id"] for e in rows if e["state"] == state)
        got = client.get(f"/v1/extractions?limit=200&state={state}").json()["extractions"]
        assert sorted(e["id"] for e in got) == expected, state


def test_events_across_documents(client, database) -> None:
    _, a = _insert(database, "a.pdf", _result("invoice", "1.00", "EUR"))
    _, b = _insert(database, "b.pdf", _result("invoice", "2.00", "EUR"))
    with db.session_scope(database) as session:
        session.add(
            ReviewEvent(
                extraction_id=a,
                reviewer="ann",
                action="confirm_field",
                field="total",
                new_value="1.00",
                machine_value="1.00",
                version=2,
            )
        )
        session.add(ReviewEvent(extraction_id=b, reviewer="bob", action="approve", version=2))
    body = client.get("/v1/events").json()
    assert body["total"] == 2 and body["reviewers"] == ["ann", "bob"]
    assert [(e["reviewer"], e["original_name"]) for e in body["events"]] == [
        ("bob", "b.pdf"),
        ("ann", "a.pdf"),
    ]
    assert body["events"][1]["machine_value"] == "1.00"
    assert client.get("/v1/events?reviewer=ann").json()["total"] == 1
    assert client.get("/v1/events?action=approve").json()["events"][0]["reviewer"] == "bob"


def test_original_file_downloads_as_an_attachment(client) -> None:
    pdf = make_invoice(102).pdf
    upload = client.post("/v1/documents", files={"file": ("my invoice.pdf", pdf)}).json()
    response = client.get(f"/v1/documents/{upload['document_id']}/file")
    assert response.status_code == 200 and response.content == pdf
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/v1/documents/{uuid.uuid4()}/file").status_code == 404


def test_the_new_reads_need_a_session_in_accounts_mode(config) -> None:
    from documind.api.app import create_app

    with db.session_scope(config.database_url) as session:
        session.execute(text("TRUNCATE sessions, users CASCADE"))
    accounts.add_user(config.database_url, "bob", "a long enough password 1", "reviewer")
    locked = dataclasses.replace(
        config,
        auth="accounts",
        public_origin="https://testserver",
        api_key="program-key",
        cookie_secure=True,
    )
    with TestClient(create_app(locked, defer=lambda _id: None), base_url="https://testserver") as c:
        for path in (
            "/v1/overview",
            "/v1/events",
            f"/v1/documents/{uuid.uuid4()}/file",
            "/v1/extractions?latest=true",
        ):
            assert c.get(path).status_code == 401, path
        assert c.get("/v1/overview", headers={"X-API-Key": "program-key"}).status_code == 200
        signed = c.post(
            "/v1/session",
            json={"username": "bob", "password": "a long enough password 1"},
            headers={"Origin": "https://testserver"},
        )
        assert signed.status_code == 200
        assert c.get("/v1/overview").status_code == 200 and c.get("/v1/events").status_code == 200
