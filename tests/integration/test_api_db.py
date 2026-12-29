"""Stage 1.6 against a real PostgreSQL (marker `db`): migrations up and down, the API, dedupli-
cation, the extraction task, and RFC 9457 errors.

Uses its own database `documind_test` on the Compose server (127.0.0.1:55432), created if
missing; the stack's own `documind` database is never touched. Start the server with
`docker compose -p documind up -d db`. Skipped when it is not reachable.
"""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import inspect, text

from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate
from documind.synth.invoice import make_invoice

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
    migrate.downgrade(TEST_URL)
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
    deferred: list[uuid.UUID] = []
    from documind.api.app import create_app

    with TestClient(create_app(config, defer=deferred.append)) as c:
        c.deferred = deferred
        yield c


def test_migrations_go_down_and_up(database) -> None:
    migrate.downgrade(database)
    tables = inspect(db.engine_for(database)).get_table_names()
    assert "documents" not in tables and "extractions" not in tables
    migrate.upgrade(database)
    tables = inspect(db.engine_for(database)).get_table_names()
    assert {"documents", "extractions"} <= set(tables)


def test_upload_queues_once_and_a_reupload_is_deduplicated(client) -> None:
    pdf = make_invoice(100).pdf
    first = client.post("/v1/documents", files={"file": ("a.pdf", pdf)})
    assert first.status_code == 202
    assert first.headers["location"] == f"/v1/extractions/{first.json()['id']}"
    again = client.post("/v1/documents", files={"file": ("renamed.pdf", pdf)})
    assert again.json()["id"] == first.json()["id"] and again.json()["deduplicated"]
    assert len(client.deferred) == 1  # queued once


def test_the_task_writes_one_result_even_when_run_twice(client, config) -> None:
    from documind.jobs.tasks import run_extraction

    response = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(101).pdf)})
    extraction_id = uuid.UUID(response.json()["id"])
    assert run_extraction(extraction_id, config) == "succeeded"
    assert run_extraction(extraction_id, config) == "succeeded"  # at-least-once delivery
    body = client.get(f"/v1/extractions/{extraction_id}").json()
    assert body["status"] == "succeeded" and body["attempts"] == 2
    truth = make_invoice(101).key_values
    assert body["result"]["fields"]["total"]["value"] == truth["total"].replace(",", "")
    document = client.get(f"/v1/documents/{body['document_id']}").json()
    assert len(document["extractions"]) == 1


def test_a_corrupt_file_is_rejected_by_the_task_not_retried(client, config) -> None:
    from documind.jobs.tasks import run_extraction

    response = client.post("/v1/documents", files={"file": ("x.pdf", b"%PDF-1.4 broken")})
    assert run_extraction(uuid.UUID(response.json()["id"]), config) == "rejected"
    body = client.get(response.headers["location"]).json()
    assert body["status"] == "rejected" and body["error"]["code"] == "corrupt_pdf"


@pytest.mark.parametrize(
    ("data", "status", "code"),
    [
        (b"hello", 415, "unsupported_media_type"),
        (b"", 400, "empty_file"),
        (b"%PDF" + b"0" * 300_000, 413, "upload_too_large"),
    ],
    ids=["text", "empty", "too_large"],
)
def test_bad_uploads_are_rfc9457_problems(client, data, status, code) -> None:
    response = client.post("/v1/documents", files={"file": ("f.pdf", data)})
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code
    assert not client.deferred


def test_unknown_ids_are_404_problems(client) -> None:
    response = client.get(f"/v1/extractions/{uuid.uuid4()}")
    assert response.status_code == 404 and response.json()["code"] == "not_found"


def test_the_review_page_gets_its_page_image_and_the_list(client, config) -> None:
    from documind.jobs.tasks import run_extraction

    response = client.post("/v1/documents", files={"file": ("inv.pdf", make_invoice(102).pdf)})
    extraction_id = response.json()["id"]
    assert client.get(f"/v1/extractions/{extraction_id}/page.png").status_code == 404  # not yet
    run_extraction(uuid.UUID(extraction_id), config)
    png = client.get(f"/v1/extractions/{extraction_id}/page.png")
    assert png.status_code == 200 and png.content[1:4] == b"PNG"
    body = client.get(f"/v1/extractions/{extraction_id}").json()
    assert body["has_page_image"] and body["result"]["words"]
    listed = client.get("/v1/extractions").json()["extractions"]
    assert listed[0]["id"] == extraction_id and listed[0]["original_name"] == "inv.pdf"
    for path in ("/", f"/review/{extraction_id}", "/static/review.js", "/static/app.css"):
        assert client.get(path).status_code == 200, path


def test_an_extraction_started_too_often_is_failed_not_run_again(client, config) -> None:
    """A file that kills its worker would be re-queued forever by the stalled-job retrier; after
    MAX_RUNS starts it is failed instead (docs/SANDBOX_DESIGN.md)."""
    from documind.jobs.tasks import MAX_RUNS, run_extraction
    from documind.storage.models import Extraction

    response = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(102).pdf)})
    extraction_id = uuid.UUID(response.json()["id"])
    with db.session_scope(config.database_url) as session:
        session.get_one(Extraction, extraction_id).attempts = MAX_RUNS  # three workers died
    assert run_extraction(extraction_id, config) == "failed"
    body = client.get(response.headers["location"]).json()
    assert body["status"] == "failed" and body["error"]["code"] == "too_many_attempts"


# --- Stage 4.1: review editing, optimistic locking, audit (docs/PHASE4_DESIGN.md) ------------


def _finished_invoice(client, config, seed: int = 103) -> tuple[str, dict]:
    from documind.jobs.tasks import run_extraction

    response = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(seed).pdf)})
    extraction_id = response.json()["id"]
    assert run_extraction(uuid.UUID(extraction_id), config) == "succeeded"
    return extraction_id, client.get(f"/v1/extractions/{extraction_id}").json()


def test_a_correction_is_stored_beside_the_machine_value_and_rechecked(client, config) -> None:
    eid, body = _finished_invoice(client, config)
    machine = body["result"]["fields"]["total"]["value"]
    assert body["version"] == 1 and body["review"]["blockers"] == []
    wrong = f"{float(machine) + 1:.2f}"
    edited = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"value": wrong, "expected_version": 1, "reviewer": "Siddhesh", "note": "typo test"},
    ).json()
    assert edited["version"] == 2 and edited["review_status"] == "pending"
    assert edited["result"]["fields"]["total"]["value"] == machine  # never overwritten
    assert edited["review"]["values"]["total"] == wrong
    assert edited["review"]["fields"]["total"]["state"] == "corrected"
    failed = {c["rule"] for c in edited["review"]["checks"] if c["outcome"] == "fail"}
    assert "R-ARITH-002" in failed
    # ADR-0072: a total that does not follow is also a critical discrepancy.
    assert edited["review"]["blockers"] == [
        "rule_failed:R-ARITH-002",
        "discrepancy_unresolved:field:total:value:total_mismatch",
    ]
    # Putting the right value back passes the rules again.
    fixed = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"value": machine, "expected_version": 2, "reviewer": "Siddhesh"},
    ).json()
    assert (
        fixed["review"]["blockers"] == []
        and fixed["review"]["fields"]["total"]["state"] == "confirmed"
    )


def test_two_edits_on_the_same_version_the_second_gets_409(client, config) -> None:
    eid, _ = _finished_invoice(client, config)
    first = client.patch(
        f"/v1/extractions/{eid}/fields/tax",
        json={"confirm": True, "expected_version": 1, "reviewer": "A"},
    )
    second = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"confirm": True, "expected_version": 1, "reviewer": "B"},
    )
    assert first.status_code == 200
    assert second.status_code == 409 and second.json()["code"] == "version_conflict"
    events = client.get(f"/v1/extractions/{eid}/events").json()["events"]
    assert [e["reviewer"] for e in events] == ["A"]  # nothing of B's was written


def test_approval_needs_the_rules_or_an_override_with_a_note(client, config) -> None:
    eid, body = _finished_invoice(client, config)
    machine = body["result"]["fields"]["total"]["value"]
    client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"value": f"{float(machine) + 1:.2f}", "expected_version": 1, "reviewer": "R"},
    )
    blocked = client.post(
        f"/v1/extractions/{eid}/approve", json={"expected_version": 2, "reviewer": "R"}
    )
    assert blocked.status_code == 422 and "R-ARITH-002" in blocked.json()["detail"]
    no_note = client.post(
        f"/v1/extractions/{eid}/approve",
        json={"expected_version": 2, "reviewer": "R", "overrides": ["R-ARITH-002"]},
    )
    assert no_note.status_code == 422 and no_note.json()["code"] == "note_required"
    override = {"expected_version": 2, "reviewer": "R", "overrides": ["R-ARITH-002"],
                "note": "printed total is wrong on the paper invoice"}  # fmt: skip
    # ADR-0072: the rule override no longer approves alone; the critical discrepancy on the
    # total must be resolved with its own reason first.
    still = client.post(f"/v1/extractions/{eid}/approve", json=override)
    assert still.status_code == 422
    assert still.json()["detail"] == "discrepancy_unresolved:field:total:value:total_mismatch"
    client.post(
        f"/v1/extractions/{eid}/discrepancies/field:total:value:total_mismatch/resolve",
        json={"expected_version": 2, "reviewer": "R", "resolution": "value_is_correct",
              "note": "printed total is wrong on the paper invoice"},
    ).raise_for_status()  # fmt: skip
    approved = client.post(
        f"/v1/extractions/{eid}/approve", json=override | {"expected_version": 3}
    ).json()
    assert approved["review_status"] == "approved" and approved["version"] == 4
    again = client.patch(
        f"/v1/extractions/{eid}/fields/tax",
        json={"confirm": True, "expected_version": 4, "reviewer": "R"},
    )
    assert again.status_code == 409 and again.json()["code"] == "already_decided"
    actions = [e["action"] for e in client.get(f"/v1/extractions/{eid}/events").json()["events"]]
    assert actions == ["correct_field", "resolve_discrepancy", "approve"]


def test_rejecting_needs_a_note_and_bad_values_are_refused(client, config) -> None:
    eid, _ = _finished_invoice(client, config)
    bad = client.patch(
        f"/v1/extractions/{eid}/fields/date",
        json={"value": "31/02/2026", "expected_version": 1, "reviewer": "R"},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_date"
    assert (
        client.post(
            f"/v1/extractions/{eid}/reject", json={"expected_version": 1, "reviewer": "R"}
        ).status_code
        == 422
    )
    rejected = client.post(
        f"/v1/extractions/{eid}/reject",
        json={"expected_version": 1, "reviewer": "R", "note": "not our supplier"},
    ).json()
    assert rejected["review_status"] == "rejected"


def test_the_review_workspace_gets_every_key_it_reads(client, config) -> None:
    """The keys review.js reads (design-system/pages/document-review.md, "Data"). A rename on
    the server would otherwise only show up as an empty panel in the browser."""
    eid, body = _finished_invoice(client, config)
    for key in ("status", "version", "review_status", "has_page_image", "document_id", "part",
                "parts", "page_from", "page_to", "config_sha256", "action"):  # fmt: skip
        assert key in body, key
    result = body["result"]
    assert {"fields", "line_items", "line_items_status", "validation", "decision", "words",
            "source"} <= result.keys()  # fmt: skip
    assert {"action", "reasons"} <= result["decision"].keys()
    for name, field in result["fields"].items():
        assert {"value", "status", "evidence", "review", "notes", "candidates", "confirmed_by",
                "derived_from", "confidence"} <= field.keys(), name  # fmt: skip
        assert {"reasons", "required"} <= field["review"].keys(), name
        for ev in field["evidence"]:
            assert {"bbox", "role", "text"} <= ev.keys()
            assert {"x0", "y0", "x1", "y1"} <= ev["bbox"].keys()
    assert {"fields", "values", "checks", "blockers"} <= body["review"].keys()
    # Verification (verification.js): effective rows, discrepancies, counts. [] means checked.
    review = body["review"]
    assert {"items", "discrepancies", "counts", "verification"} <= review.keys()
    assert isinstance(review["discrepancies"], list) and isinstance(review["items"], list)
    for sev in ("critical", "warning", "info"):
        assert {"open", "total"} <= review["counts"][sev].keys()
    for row in review["items"]:
        assert {"row", "line", "origin", "removed", "removal", "description", "quantity",
                "unit_price", "tax_rate", "amount", "machine", "reviewed",
                "computed"} <= row.keys()  # fmt: skip
    for d in review["discrepancies"]:
        assert {"id", "code", "severity", "target", "message", "why_severity", "value",
                "machine_value", "candidates", "signals", "crop", "status",
                "resolution"} <= d.keys()  # fmt: skip
        for c in d["candidates"]:
            assert {"value", "supports"} <= c.keys()
    # The queue: the list carries what the page filters on.
    listed = client.get("/v1/extractions?limit=200").json()["extractions"]
    row = next(e for e in listed if e["id"] == eid)
    assert {"status", "action", "review_status", "original_name"} <= row.keys()
    client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    after = client.get(f"/v1/extractions/{eid}").json()
    checked = after["review"]["fields"]["total"]
    assert checked["state"] == "confirmed" and checked["by"] == "R" and checked["at"]
    # Fields nobody touched have no human state: the page must show them as machine-read.
    assert set(after["review"]["fields"]) == {"total"}
    events = client.get(f"/v1/extractions/{eid}/events").json()["events"]
    assert [(e["action"], e["field"], e["reviewer"]) for e in events] == [
        ("confirm_field", "total", "R")
    ]
    assert events[0]["at"]


def test_the_audit_trail_cannot_be_changed(client, config, database) -> None:
    eid, _ = _finished_invoice(client, config)
    client.patch(
        f"/v1/extractions/{eid}/fields/tax",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    for statement in (
        "UPDATE review_events SET reviewer = 'someone else'",
        "DELETE FROM review_events",
    ):
        with pytest.raises(Exception, match="append-only"):
            with db.session_scope(database) as session:
                session.execute(text(statement))


def test_writes_need_the_api_key_when_one_is_set(config) -> None:
    from dataclasses import replace

    from documind.api.app import create_app

    with TestClient(create_app(replace(config, api_key="s3cret"), defer=lambda _: None)) as c:
        url = f"/v1/extractions/{uuid.uuid4()}/fields/total"
        body = {"confirm": True, "expected_version": 1, "reviewer": "R"}
        assert c.patch(url, json=body).status_code == 401
        assert c.patch(url, json=body, headers={"X-API-Key": "s3cret"}).status_code == 404


def test_approved_reviews_export_as_training_data(client, config, tmp_path) -> None:
    import json

    from documind.review import export_corrections

    eid, body = _finished_invoice(client, config)
    machine = body["result"]["fields"]["supplier_name"]["value"]
    client.patch(
        f"/v1/extractions/{eid}/fields/supplier_name",
        json={"value": machine + " GmbH", "expected_version": 1, "reviewer": "R"},
    )
    client.post(f"/v1/extractions/{eid}/approve", json={"expected_version": 2, "reviewer": "R"})
    out = tmp_path / "corrections.jsonl"
    assert export_corrections(config.database_url, out) == 1
    [line] = [json.loads(x) for x in out.read_text().splitlines()]
    assert line["corrected"] == ["supplier_name"]
    assert line["machine"]["supplier_name"] == machine
    assert line["effective"]["supplier_name"] == machine + " GmbH"


# --- Stage 4.3: deletion, retention, fsck (docs/PHASE4_DESIGN.md) ------------------------------


def _counts(database) -> tuple[int, int, int]:
    with db.session_scope(database) as session:
        return tuple(
            session.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
            for t in ("documents", "extractions", "review_events")
        )


def test_deleting_a_document_leaves_only_a_tombstone(client, config, database) -> None:
    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import fsck

    eid, body = _finished_invoice(client, config)
    client.patch(
        f"/v1/extractions/{eid}/fields/tax",
        json={"confirm": True, "expected_version": 1, "reviewer": "R"},
    )
    blobs = BlobStore(config.blob_dir)
    assert len(list(blobs.iter_hashes())) == 2  # the original and the page image
    response = client.delete(
        f"/v1/documents/{body['document_id']}", params={"by": "R", "reason": "GDPR request"}
    )
    assert response.status_code == 200
    assert response.json()["deleted"]["events"] == 1 and response.json()["deleted"]["blobs"] == 2
    assert list(blobs.iter_hashes()) == []
    assert _counts(database) == (0, 0, 1)  # one row left: the tombstone
    with db.session_scope(database) as session:
        tombstone = session.execute(
            text("SELECT action, reviewer, note, extraction_id, document_sha256 FROM review_events")
        ).one()
    assert tombstone[:4] == ("document_deleted", "R", "GDPR request", None)
    assert fsck(config.database_url, blobs).clean
    assert (
        client.delete(f"/v1/documents/{body['document_id']}", params={"by": "R"}).status_code == 404
    )


def test_a_job_for_a_deleted_document_does_nothing(client, config) -> None:
    from documind.jobs.tasks import run_extraction
    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import delete_document, fsck

    response = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(104).pdf)})
    body = response.json()
    blobs = BlobStore(config.blob_dir)
    delete_document(config.database_url, blobs, uuid.UUID(body["document_id"]), "R")
    assert run_extraction(uuid.UUID(body["id"]), config) == "deleted"
    assert fsck(config.database_url, blobs).clean


def test_deleted_while_processing_leaves_no_page_image(client, config, monkeypatch) -> None:
    from documind.jobs import tasks
    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import delete_document, fsck

    response = client.post("/v1/documents", files={"file": ("a.pdf", make_invoice(105).pdf)})
    body = response.json()
    blobs = BlobStore(config.blob_dir)
    real = tasks.process_all

    def process_then_delete(*args, **kwargs):
        results = real(*args, **kwargs)
        delete_document(config.database_url, blobs, uuid.UUID(body["document_id"]), "R")
        return results

    monkeypatch.setattr(tasks, "process_all", process_then_delete)
    assert tasks.run_extraction(uuid.UUID(body["id"]), config) == "deleted"
    assert list(blobs.iter_hashes()) == [] and fsck(config.database_url, blobs).clean


def test_fsck_finds_the_damage_and_repairs_what_it_can(client, config, database) -> None:
    import os
    import time

    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import delete_document, fsck

    eid, body = _finished_invoice(client, config)
    other_id, other = _finished_invoice(client, config, seed=106)
    blobs = BlobStore(config.blob_dir)
    orphan = blobs.put_bytes(b"left behind by a crash")
    temp = blobs.path(orphan).parent / ".incoming-dead"
    temp.write_bytes(b"half")
    os.utime(temp, (time.time() - 7200, time.time() - 7200))
    with db.session_scope(database) as session:
        stuck = "UPDATE extractions SET status = 'running', started_at = now() - interval '2 hours'"
        session.execute(text(stuck + " WHERE id = :id"), {"id": eid})
        sha = session.execute(
            text("SELECT sha256 FROM documents WHERE id = :id"), {"id": other["document_id"]}
        ).scalar_one()
    blobs.delete(sha)  # an original lost on disk
    report = fsck(config.database_url, blobs)
    kinds = sorted(p["kind"] for p in report.problems)
    assert kinds == ["missing_blob", "orphan_blob", "stale_temp", "stuck_extraction"]
    repaired = fsck(config.database_url, blobs, repair=True)
    assert [p["kind"] for p in repaired.problems] == ["missing_blob"]  # a person must decide
    assert client.get(f"/v1/extractions/{eid}").json()["error"]["code"] == "stuck"
    delete_document(config.database_url, blobs, uuid.UUID(other["document_id"]), "R", "file lost")
    assert fsck(config.database_url, blobs).clean


def test_retention_deletes_only_old_documents(client, config, database) -> None:
    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import purge_older_than

    _, old = _finished_invoice(client, config, seed=107)
    _, new = _finished_invoice(client, config, seed=108)
    with db.session_scope(database) as session:
        session.execute(
            text("UPDATE documents SET created_at = now() - interval '40 days' WHERE id = :id"),
            {"id": old["document_id"]},
        )
    deleted = purge_older_than(config.database_url, BlobStore(config.blob_dir), 30)
    assert [d.document_id for d in deleted] == [old["document_id"]]
    assert client.get(f"/v1/documents/{new['document_id']}").status_code == 200


# --- Stage 4.4: logs, metrics, reprocessing (docs/PHASE4_DESIGN.md) ---------------------------


def test_logs_never_contain_document_values(client, config, tmp_path) -> None:
    """Process, review and delete a document whose values are known; no log line may contain
    a value, the file name, the reviewer's name, a note or a deletion reason."""
    import io
    import logging

    from documind.jobs.tasks import run_extraction
    from documind.logs import JsonFormatter

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        invoice = make_invoice(109)
        response = client.post(
            "/v1/documents", files={"file": ("Priya-Secret-Invoice.pdf", invoice.pdf)}
        )
        eid = response.json()["id"]
        run_extraction(uuid.UUID(eid), config)
        client.patch(
            f"/v1/extractions/{eid}/fields/tax",
            json={"confirm": True, "expected_version": 1, "reviewer": "Priya Reviewer",
                  "note": "private note 4711"},
        )  # fmt: skip
        logging.getLogger("documind.test").exception(
            "a failure quoting the page", exc_info=ValueError(invoice.key_values["supplier"])
        )
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:1", "DELETE", "/v1/documents/x?by=Priya+Reviewer&reason=erasure+4711",
            "1.1", 200,
        )  # fmt: skip
        client.delete(
            f"/v1/documents/{response.json()['document_id']}",
            params={"by": "Priya Reviewer", "reason": "erasure 4711"},
        )
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    logs = stream.getvalue()
    assert "extraction succeeded" in logs  # the logs are there...
    kv = invoice.key_values
    secrets = [kv["supplier"], kv["invoice_number"], kv["total"], kv["total"].replace(",", ""),
               kv["invoice_date"], "Priya", "private note", "4711"]  # fmt: skip
    leaked = [s for s in secrets if s in logs]
    assert leaked == []  # ...and say nothing about the document


def test_metrics_count_without_values(client, config) -> None:
    eid, body = _finished_invoice(client, config, seed=110)
    text_ = client.get("/metrics").text
    assert 'documind_extractions{status="succeeded"} 1' in text_
    assert 'documind_decisions{action="accept"} 1' in text_
    assert 'documind_processing_seconds_bucket{path="text_layer",le="+Inf"} 1' in text_
    assert "documind_build_info{" in text_
    assert body["result"]["fields"]["supplier_name"]["value"] not in text_


def test_reprocess_queues_new_extractions_after_a_settings_change(client, config) -> None:
    from dataclasses import replace

    from documind.extraction.extract import ExtractionSettings
    from documind.jobs.tasks import reprocess

    _finished_invoice(client, config, seed=111)
    queued: list = []
    assert reprocess(config, defer=queued.append) == {"documents": 1, "queued": 0}
    changed = replace(config, extraction=ExtractionSettings(date_order="MDY"))
    assert reprocess(changed, defer=queued.append) == {"documents": 1, "queued": 1}
    assert reprocess(changed, defer=queued.append) == {"documents": 1, "queued": 0}
    assert len(queued) == 1


# --- Stage 6.1: several documents in one file ---------------------------------------------------


def test_a_batch_pdf_gives_one_extraction_per_document(client, config) -> None:
    from documind.jobs.tasks import run_extraction
    from documind.storage.blobs import BlobStore
    from documind.storage.lifecycle import fsck
    from documind.synth.multipage import make_batch

    batch = make_batch([("invoice", 9102), ("receipt", 9103), ("long", 9104)])
    response = client.post("/v1/documents", files={"file": ("batch.pdf", batch.pdf)})
    body = response.json()
    assert run_extraction(uuid.UUID(body["id"]), config) == "succeeded"
    assert run_extraction(uuid.UUID(body["id"]), config) == "succeeded"  # again: no duplicates
    document = client.get(f"/v1/documents/{body['document_id']}").json()
    parts = sorted(document["extractions"], key=lambda e: e["part"])
    assert [(e["part"], e["parts"], e["page_from"], e["page_to"]) for e in parts] == [
        (0, 3, 1, 1), (1, 3, 2, 2), (2, 3, 3, 4),
    ]  # fmt: skip
    numbers = [
        client.get(f"/v1/extractions/{e['id']}").json()["result"]["fields"]["document_number"][
            "value"
        ]
        for e in parts
    ]
    assert numbers == [g["fields"]["document_number"] for g in batch.gold]
    deleted = client.delete(f"/v1/documents/{body['document_id']}", params={"by": "R"}).json()
    assert deleted["deleted"]["extractions"] == 3
    assert fsck(config.database_url, BlobStore(config.blob_dir)).clean


# --- Live list: changes pushed as Server-Sent Events (migration 0006, api/live.py) -------------


async def _still_connected() -> bool:
    return False


def test_every_extraction_change_is_pushed_to_the_live_stream(client, config) -> None:
    import asyncio
    import json

    from documind.api import live
    from documind.jobs.tasks import run_extraction

    async def scenario() -> tuple[str, list[str]]:
        stream = live.extraction_changes(config.database_url, _still_connected, heartbeat=0.5)
        try:
            assert (await anext(stream)).startswith("retry: ")  # open at once
            pdf = make_invoice(9301).pdf
            up = await asyncio.to_thread(
                client.post, "/v1/documents", files={"file": ("a.pdf", pdf)}
            )
            extraction_id = up.json()["id"]
            events = [await asyncio.wait_for(anext(stream), 10)]
            await asyncio.to_thread(run_extraction, uuid.UUID(extraction_id), config)
            while len([e for e in events if e.startswith("event:")]) < 3:
                events.append(await asyncio.wait_for(anext(stream), 10))
            events.append(await asyncio.wait_for(anext(stream), 10))  # quiet: a heartbeat
            return extraction_id, events
        finally:
            await stream.aclose()

    extraction_id, events = asyncio.run(scenario())
    changes = [json.loads(e.split("data: ", 1)[1]) for e in events if e.startswith("event: change")]
    assert changes == [
        {"id": extraction_id, "status": "queued", "op": "insert"},
        {"id": extraction_id, "status": "running", "op": "update"},
        {"id": extraction_id, "status": "succeeded", "op": "update"},
    ]
    assert events[-1] == ": ping\n\n"


def test_the_stream_endpoint_is_an_event_stream(client, monkeypatch) -> None:
    from documind.api import live

    async def two_lines(database_url, is_disconnected, heartbeat=live.HEARTBEAT):
        yield "retry: 3000\n\n"
        yield 'event: change\ndata: {"id": "x"}\n\n'

    monkeypatch.setattr(live, "extraction_changes", two_lines)
    response = client.get("/v1/extractions/stream")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in response.headers["cache-control"]
    assert response.text == 'retry: 3000\n\nevent: change\ndata: {"id": "x"}\n\n'


def test_an_audit_event_records_the_version_it_produced(client, config) -> None:
    """Regression: `_write` read `extraction.version` after the UPDATE had refreshed it, so every
    event recorded one more than the version its write produced (found by the review-UI work)."""
    eid, body = _finished_invoice(client, config)
    machine = body["result"]["fields"]["total"]["value"]
    edited = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"value": machine, "confirm": True, "expected_version": 1, "reviewer": "t"},
    ).json()
    events = client.get(f"/v1/extractions/{eid}/events").json()["events"]
    assert edited["version"] == 2
    assert [e["version"] for e in events] == [2]
