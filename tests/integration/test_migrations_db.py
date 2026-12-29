"""Sprint 1, S3 against a real PostgreSQL (marker `db`): every database DocuMind meets upgrades to
the head, keeps its rows, and can go back to production's revision.

The starting points are the revisions databases are really at: empty (a new install), 0005
(production on 2026-11-14) and 0006 (development, with the live-list trigger). Each test uses its
own throwaway database on the Compose server, dropped afterwards.
"""

import os
import uuid

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import inspect, text

from documind.storage import db, migrate

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
PREFIX = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test") + "_mig"
HEAD = "0010"


@pytest.fixture
def scratch():
    """A new empty database; yields its SQLAlchemy URL; dropped afterwards."""
    name = f"{PREFIX}_{uuid.uuid4().hex[:8]}"
    try:
        with psycopg.connect(SERVER, autocommit=True, connect_timeout=3) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    except psycopg.OperationalError:
        pytest.skip("the Compose database on 127.0.0.1:55432 is not running")
    url = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{name}"
    yield url
    db.engine_for(url).dispose()
    with psycopg.connect(SERVER, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def revision(url: str) -> str:
    with db.session_scope(url) as session:
        return session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def has_trigger(url: str) -> bool:
    with db.session_scope(url) as session:
        found = session.execute(
            text("SELECT 1 FROM pg_trigger WHERE tgname = 'extraction_changes'")
        ).first()
        return found is not None


def columns(url: str) -> set[str]:
    return {c["name"] for c in inspect(db.engine_for(url)).get_columns("extractions")}


def add_rows(url: str) -> uuid.UUID:
    """A document and its extraction, as a database at 0005 or 0006 holds them."""
    document, extraction = uuid.uuid4(), uuid.uuid4()
    with db.session_scope(url) as session:
        session.execute(
            text(
                "INSERT INTO documents (id, sha256, media_type, size_bytes) "
                "VALUES (:id, :sha, 'application/pdf', 10)"
            ),
            {"id": document, "sha": uuid.uuid4().hex * 2},
        )
        session.execute(
            text(
                "INSERT INTO extractions (id, document_id, config_sha256, status) "
                "VALUES (:id, :doc, :cfg, 'succeeded')"
            ),
            {"id": extraction, "doc": document, "cfg": "a" * 64},
        )
    return extraction


def test_a_new_install_upgrades_to_the_head(scratch) -> None:
    migrate.upgrade(scratch)
    assert revision(scratch) == HEAD
    assert has_trigger(scratch) and "fingerprint" in columns(scratch)


@pytest.mark.parametrize("start", ["0005", "0006", "0007"])
def test_production_and_development_revisions_upgrade_and_keep_their_rows(scratch, start) -> None:
    migrate.upgrade(scratch, start)
    extraction = add_rows(scratch)
    migrate.upgrade(scratch)
    assert revision(scratch) == HEAD
    with db.session_scope(scratch) as session:
        row = session.execute(
            text("SELECT status, fingerprint FROM extractions WHERE id = :id"), {"id": extraction}
        ).one()
    assert row.status == "succeeded" and row.fingerprint is None  # old rows: no record
    assert has_trigger(scratch)


def test_the_head_goes_back_to_production_revision_and_up_again(scratch) -> None:
    migrate.upgrade(scratch)
    extraction = add_rows(scratch)
    migrate.downgrade(scratch, "0005")
    assert revision(scratch) == "0005"
    assert not has_trigger(scratch) and "fingerprint" not in columns(scratch)
    with db.session_scope(scratch) as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM extractions WHERE id = :id"), {"id": extraction}
            ).scalar_one()
            == 1
        )  # the rows survive the way down
    migrate.upgrade(scratch)
    assert revision(scratch) == HEAD and has_trigger(scratch)


def test_0008_adds_item_review_beside_old_rows_and_keeps_the_audit_append_only(scratch) -> None:
    """ADR-0072: existing extractions get empty item reviews; the audit gains the machine's value
    and longer field names, and still refuses changes to its rows."""
    migrate.upgrade(scratch, "0007")
    extraction = add_rows(scratch)
    migrate.upgrade(scratch)
    assert {"reviewed_items", "resolved_discrepancies"} <= columns(scratch)
    events = {c["name"]: c for c in inspect(db.engine_for(scratch)).get_columns("review_events")}
    assert "machine_value" in events and events["field"]["type"].length == 64
    with db.session_scope(scratch) as session:
        row = session.execute(
            text("SELECT reviewed_items, resolved_discrepancies FROM extractions WHERE id = :id"),
            {"id": extraction},
        ).one()
        assert row.reviewed_items == {} and row.resolved_discrepancies == {}
        session.execute(
            text(
                "INSERT INTO review_events (extraction_id, reviewer, action, field, machine_value)"
                " VALUES (:id, 't', 'correct_item', 'line_items[m4].unit_price', '370')"
            ),
            {"id": extraction},
        )
    with pytest.raises(Exception, match="append-only"), db.session_scope(scratch) as session:
        session.execute(text("UPDATE review_events SET machine_value = '5.70'"))


def test_a_database_from_mains_old_0007_gets_the_live_list_trigger(scratch) -> None:
    """`main` once carried 0007 revising 0005, without 0006. Such a database says "0007" but has
    no live-list trigger; 0008 repairs it instead of skipping 0006 for good (ADR-0072 S3)."""
    migrate.upgrade(scratch, "0005")
    extraction = add_rows(scratch)
    with db.session_scope(scratch) as session:  # what main's 0007 did, on top of 0005
        session.execute(text("ALTER TABLE extractions ADD COLUMN fingerprint JSONB"))
        session.execute(text("UPDATE alembic_version SET version_num = '0007'"))
    assert revision(scratch) == "0007" and not has_trigger(scratch)
    migrate.upgrade(scratch)
    assert revision(scratch) == HEAD and has_trigger(scratch)
    assert {"fingerprint", "reviewed_items", "resolved_discrepancies"} <= columns(scratch)
    with db.session_scope(scratch) as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM extractions WHERE id = :id"), {"id": extraction}
            ).scalar_one()
            == 1
        )
