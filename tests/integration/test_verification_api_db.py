"""The verification workflow through the HTTP API against a real PostgreSQL (ADR-0072, S2/S3).

The extraction under review is the stored result of photo-7343, the Garden-gloves receipt (our
own synthetic data, `tests/fixtures/verification/`). It is inserted as the worker would store
it, so these tests exercise exactly the stored shape. Uses its own database
(`DOCUMIND_TEST_DATABASE` + "_verify"), dropped and migrated at the start.
"""

import json
import os
import uuid
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text

from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings
from documind.storage import db, migrate

pytestmark = pytest.mark.db
SERVER = os.environ.get(
    "DOCUMIND_TEST_SERVER", "postgresql://documind:documind@127.0.0.1:55432/postgres"
)
NAME = os.environ.get("DOCUMIND_TEST_DATABASE", "documind_test") + "_verify"
URL = f"postgresql+psycopg://documind:documind@127.0.0.1:55432/{NAME}"
FIXTURE = Path(__file__).parents[1] / "fixtures" / "verification" / "photo-7343.result.json"
GLOVES = "item:m4:amount:lost_decimal"
SUM = "document:line_items:sum:items_unbalanced"
DATE = "field:date:value:date_out_of_range"
FUTURE = "2099-12-11"
# The values that make the 15 rows add up to the confirmed subtotal 274.64 (the engine's unique
# sum-consistent assignment; a person still has to type them).
CONSISTENT = {
    "m4": "5.70",
    "m6": "7.53",
    "m11": "55.59",
    "m15": "12.72",
    "m16": "35.79",
    "m19": "29.72",
}


@pytest.fixture(scope="module")
def database() -> str:
    try:
        with psycopg.connect(SERVER, autocommit=True, connect_timeout=3) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (NAME,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(NAME)))
    except psycopg.OperationalError:
        pytest.skip("the Compose database on 127.0.0.1:55432 is not running")
    migrate.downgrade(URL)
    migrate.upgrade(URL)
    return URL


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

    with TestClient(create_app(config, defer=lambda _: None)) as c:
        yield c


@pytest.fixture
def eid(config) -> str:
    """The Garden-gloves receipt, stored as a finished extraction waiting for review."""
    # The receipt's date must stay out of range whenever the tests run: its own 2026-12-11 was in
    # the future only until that day came.
    stored = FIXTURE.read_text(encoding="utf-8").replace("2026-12-11", FUTURE)
    result = json.loads(stored)
    document, extraction = uuid.uuid4(), uuid.uuid4()
    with db.session_scope(config.database_url) as session:
        session.execute(
            text(
                "INSERT INTO documents (id, sha256, media_type, size_bytes, original_name) "
                "VALUES (:id, :sha, 'image/jpeg', 1000, 'photo-7343.jpg')"
            ),
            {"id": document, "sha": result["source"]["sha256"]},
        )
        session.execute(
            text(
                "INSERT INTO extractions (id, document_id, config_sha256, status, action, result, "
                "attempts) VALUES (:id, :doc, :cfg, 'succeeded', 'human_review', "
                "CAST(:result AS JSONB), 1)"
            ),
            {"id": extraction, "doc": document, "cfg": "0" * 64, "result": json.dumps(result)},
        )
    return str(extraction)


def get(client, eid) -> dict:
    return client.get(f"/v1/extractions/{eid}").json()


def by_id(body) -> dict[str, dict]:
    return {d["id"]: d for d in body["review"]["discrepancies"]}


def events(client, eid) -> list[dict]:
    return client.get(f"/v1/extractions/{eid}/events").json()["events"]


def patch_item(client, eid, row, version, **body):
    return client.patch(
        f"/v1/extractions/{eid}/items/{row}",
        json={"expected_version": version, "reviewer": "R"} | body,
    )


def resolve(client, eid, did, version, note="checked on the paper receipt"):
    return client.post(
        f"/v1/extractions/{eid}/discrepancies/{quote(did, safe='')}/resolve",
        json={"expected_version": version, "reviewer": "R", "resolution": "value_is_correct"}
        | ({"note": note} if note is not None else {}),
    )


# ---------------------------------------------------------------- the Garden-gloves regression


def test_garden_gloves_end_to_end(client, eid) -> None:
    """E6: detected, flagged with its evidence, 5.70 offered but not applied, approval blocked
    (even with every rule overridden), 370 kept as the original, the correction audited, and
    approval possible once the evidence is dealt with."""
    body = get(client, eid)
    gloves = by_id(body)[GLOVES]
    assert gloves["severity"] == "critical" and gloves["status"] == "open"
    assert gloves["value"] == gloves["machine_value"] == "370"
    assert gloves["candidates"][0]["value"] == "5.70"
    assert gloves["evidence"][0]["text"] == "370" and gloves["crop"]["page"] == 0
    assert f"discrepancy_unresolved:{GLOVES}" in body["review"]["blockers"]
    assert body["review"]["counts"]["critical"]["open"] >= 7
    assert body["review"]["verification"]["version"] == 2
    row = next(r for r in body["review"]["items"] if r["row"] == "m4")
    assert row["amount"] == "370" and row["reviewed"] == {}  # nothing applied by itself

    overrides = sorted({c["rule"] for c in body["review"]["checks"] if c["outcome"] == "fail"})
    legacy = client.post(
        f"/v1/extractions/{eid}/approve",
        json={"expected_version": 1, "reviewer": "R", "overrides": overrides + [GLOVES],
              "note": "override everything"},
    )  # fmt: skip
    assert (
        legacy.status_code == 422 and f"discrepancy_unresolved:{GLOVES}" in legacy.json()["detail"]
    )

    version = 1
    for row_id, amount in CONSISTENT.items():
        r = patch_item(client, eid, row_id, version, amount=amount, note="as printed")
        assert r.status_code == 200, r.text
        version += 1
    r = client.patch(
        f"/v1/extractions/{eid}/fields/date",
        json={"value": "2026-11-12", "expected_version": version, "reviewer": "R"},
    )
    assert r.status_code == 200
    version += 1
    body = r.json()
    assert body["review"]["blockers"] == []
    assert body["review"]["counts"]["critical"] == {"open": 0, "total": 0}
    m4 = next(i for i in body["result"]["line_items"] if i["line"] == 4)
    assert m4["amount"] == "370"  # the machine's output is never overwritten
    assert next(r for r in body["review"]["items"] if r["row"] == "m4")["amount"] == "5.70"

    trail = events(client, eid)
    first = trail[0]
    assert (first["action"], first["field"], first["machine_value"]) == (
        "correct_item", "line_items[m4].amount", "370",
    )  # fmt: skip
    assert (first["old_value"], first["new_value"], first["reviewer"], first["note"]) == (
        "370", "5.70", "R", "as printed",
    )  # fmt: skip
    assert first["at"] and first["version"] == 2

    approved = client.post(
        f"/v1/extractions/{eid}/approve", json={"expected_version": version, "reviewer": "R"}
    )
    assert approved.status_code == 200 and approved.json()["review_status"] == "approved"


# ---------------------------------------------------------------- resolutions


def test_resolving_needs_a_reason_and_is_recorded(client, eid) -> None:
    missing = resolve(client, eid, GLOVES, 1, note=None)
    blank = resolve(client, eid, GLOVES, 1, note="  ")
    assert missing.status_code == blank.status_code == 422
    assert missing.json()["code"] == blank.json()["code"] == "note_required"
    assert events(client, eid) == []
    done = resolve(client, eid, GLOVES, 1)
    assert done.status_code == 200
    d = by_id(done.json())[GLOVES]
    assert d["status"] == "resolved" and d["resolution"]["note"] == "checked on the paper receipt"
    assert f"discrepancy_unresolved:{GLOVES}" not in done.json()["review"]["blockers"]
    (event,) = events(client, eid)
    assert (event["action"], event["field"], event["old_value"], event["new_value"]) == (
        "resolve_discrepancy", GLOVES, "370", "value_is_correct",
    )  # fmt: skip
    assert event["machine_value"] == "370" and event["note"] == "checked on the paper receipt"


def test_a_changed_value_reopens_an_old_resolution(client, eid) -> None:
    assert resolve(client, eid, SUM, 1).status_code == 200
    assert by_id(get(client, eid))[SUM]["status"] == "resolved"
    patch_item(client, eid, "m5", 2, amount="9.30", note="typo").raise_for_status()
    assert by_id(get(client, eid))[SUM]["status"] == "open"  # the rows changed after it
    assert resolve(client, eid, DATE, 3).status_code == 200
    client.patch(
        f"/v1/extractions/{eid}/fields/date",
        json={"value": "2099-12-12", "expected_version": 4, "reviewer": "R"},
    ).raise_for_status()
    assert by_id(get(client, eid))[DATE]["status"] == "open"


def test_confirming_a_doubted_value_needs_a_reason_and_then_resolves_it(client, eid) -> None:
    bare = patch_item(client, eid, "m4", 1, confirm=["amount"])
    assert bare.status_code == 422 and bare.json()["code"] == "note_required"
    assert GLOVES in bare.json()["detail"]
    kept = patch_item(client, eid, "m4", 1, confirm=["amount"], note="the receipt says 370")
    assert kept.status_code == 200
    assert by_id(kept.json())[GLOVES]["status"] == "resolved"
    assert [e["action"] for e in events(client, eid)] == ["confirm_item", "resolve_discrepancy"]
    date = client.patch(
        f"/v1/extractions/{eid}/fields/date",
        json={"confirm": True, "expected_version": 2, "reviewer": "R"},
    )
    assert date.status_code == 422 and date.json()["code"] == "note_required"


def test_a_discrepancy_id_works_encoded_and_raw_and_unknown_ids_are_404(client, eid) -> None:
    raw = client.post(
        f"/v1/extractions/{eid}/discrepancies/{GLOVES}/resolve",
        json={"expected_version": 1, "reviewer": "R", "resolution": "not_applicable", "note": "n"},
    )
    assert raw.status_code == 200
    assert resolve(client, eid, SUM, 2).status_code == 200  # encoded
    unknown = resolve(client, eid, "item:m99:amount:lost_decimal", 3)
    assert unknown.status_code == 404 and unknown.json()["code"] == "unknown_discrepancy"


# ---------------------------------------------------------------- line-item editing


def test_a_row_can_be_added_computed_removed_and_restored(client, eid) -> None:
    added = client.post(
        f"/v1/extractions/{eid}/items",
        json={"expected_version": 1, "reviewer": "R", "after": "m23", "description": "Bag",
              "quantity": "2", "unit_price": "0.05", "note": "missed by OCR"},
    )  # fmt: skip
    assert added.status_code == 201
    row = next(r for r in added.json()["review"]["items"] if r["row"] == added.json()["added_row"])
    assert row["line"] is None and row["origin"] == "added"
    assert row["amount"] == "0.10" and row["computed"] == ["amount"]
    assert added.json()["review"]["items"][-1]["row"] == row["row"]  # after the last row

    no_reason = patch_item(client, eid, "m6", 2, removed=True)
    assert no_reason.status_code == 422 and no_reason.json()["code"] == "note_required"
    removed = patch_item(client, eid, "m6", 2, removed=True, note="printed twice")
    assert removed.status_code == 200
    assert "item:m6:amount:item_amount_missing" not in by_id(removed.json())
    edit_removed = patch_item(client, eid, "m6", 3, amount="7.53")
    assert edit_removed.status_code == 422 and edit_removed.json()["code"] == "row_removed"
    restored = patch_item(client, eid, "m6", 3, removed=False, note="it was not")
    assert "item:m6:amount:item_amount_missing" in by_id(restored.json())
    actions = [(e["action"], e["field"]) for e in events(client, eid)]
    assert actions[0] == ("add_item", f"line_items[{row['row']}]")
    assert actions[-2:] == [("remove_item", "line_items[m6]"), ("restore_item", "line_items[m6]")]


def test_a_correction_never_overwrites_the_machine_output(client, eid) -> None:
    before = get(client, eid)["result"]
    after = patch_item(client, eid, "m16", 1, amount="35.79", unit_price="11.93").json()
    assert after["result"] == before
    row = next(r for r in after["review"]["items"] if r["row"] == "m16")
    assert row["machine"]["amount"] == "35519" and row["amount"] == "35.79"
    assert row["reviewed"]["unit_price"]["state"] == "confirmed"  # same as the machine read
    assert (
        row["reviewed"]["amount"]["state"] == "corrected" and row["reviewed"]["amount"]["by"] == "R"
    )


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"amount": "5,70"}, "invalid_amount"),
        ({"amount": "-1.00"}, "negative_amount"),
        ({"quantity": "0"}, "invalid_quantity"),
        ({"tax_rate": "120"}, "invalid_tax_rate"),
        ({"description": " "}, "description_required"),
        ({"confirm": ["quantity"]}, "nothing_to_confirm"),
    ],
)
def test_bad_item_values_are_refused_and_nothing_is_written(client, eid, body, code) -> None:
    r = patch_item(client, eid, "m4", 1, **body)
    assert r.status_code == 422 and r.json()["code"] == code
    assert get(client, eid)["version"] == 1 and events(client, eid) == []


def test_unknown_rows_are_404(client, eid) -> None:
    assert patch_item(client, eid, "m999", 1, amount="1.00").status_code == 404
    r = client.post(
        f"/v1/extractions/{eid}/items",
        json={"expected_version": 1, "reviewer": "R", "after": "m999", "description": "x"},
    )
    assert r.status_code == 404


def test_stale_versions_get_409_and_write_nothing(client, eid) -> None:
    assert patch_item(client, eid, "m4", 1, amount="5.70").status_code == 200
    stale = [
        patch_item(client, eid, "m6", 1, amount="7.53"),
        client.post(
            f"/v1/extractions/{eid}/items",
            json={"expected_version": 1, "reviewer": "R", "description": "Bag", "amount": "0.10"},
        ),
        resolve(client, eid, SUM, 1),
        client.post(
            f"/v1/extractions/{eid}/approve", json={"expected_version": 1, "reviewer": "R"}
        ),
    ]
    assert [r.status_code for r in stale] == [409] * 4
    assert {r.json()["code"] for r in stale} == {"version_conflict"}
    assert len(events(client, eid)) == 1 and get(client, eid)["version"] == 2


def test_a_decided_extraction_takes_no_item_edits(client, eid) -> None:
    client.post(
        f"/v1/extractions/{eid}/reject",
        json={"expected_version": 1, "reviewer": "R", "note": "duplicate upload"},
    ).raise_for_status()
    r = patch_item(client, eid, "m4", 2, amount="5.70")
    assert r.status_code == 409 and r.json()["code"] == "already_decided"


def test_unfinished_extractions_have_no_review_block(client, config, eid) -> None:
    with db.session_scope(config.database_url) as session:
        session.execute(text("UPDATE extractions SET status = 'queued', result = NULL"))
    assert get(client, eid)["review"] is None


# ---------------------------------------------------------------- audit F-07 (remediation R-06)


@pytest.mark.parametrize("typed", ["370", "370.00", " 370.0 "])
def test_retyping_the_doubted_amount_is_confirming_it_and_needs_a_reason(client, eid, typed):
    """Before R-06, "370" was stored as "370.00", compared with the machine's "370" as text,
    recorded as a correction, and the critical lost-decimal doubt closed with no reason."""
    bare = patch_item(client, eid, "m4", 1, amount=typed)
    assert bare.status_code == 422 and bare.json()["code"] == "note_required"
    kept = patch_item(client, eid, "m4", 1, amount=typed, note="the receipt says 370")
    assert kept.status_code == 200
    assert by_id(kept.json())[GLOVES]["status"] == "resolved"
    assert [e["action"] for e in events(client, eid)] == ["confirm_item", "resolve_discrepancy"]


def test_a_real_correction_of_the_doubted_amount_needs_no_reason(client, eid) -> None:
    fixed = patch_item(client, eid, "m4", 1, amount="3.70")
    assert fixed.status_code == 200
    assert [e["action"] for e in events(client, eid)] == ["correct_item"]
    assert GLOVES not in {d["id"] for d in get(client, eid)["review"]["discrepancies"]}


def test_retyping_a_money_fields_number_is_a_confirmation(client, eid, config) -> None:
    with db.session_scope(config.database_url) as session:  # a total read with one decimal
        session.execute(
            text(
                "UPDATE extractions SET result = jsonb_set(result, '{fields,total,value}',"
                " '\"274.6\"') WHERE id = :id"
            ),
            {"id": eid},
        )
    typed = client.patch(
        f"/v1/extractions/{eid}/fields/total",
        json={"value": "274.60", "expected_version": 1, "reviewer": "R", "note": "as printed"},
    )
    assert typed.status_code == 200, typed.text
    [event, *_] = events(client, eid)
    assert (event["action"], event["new_value"], event["machine_value"]) == (
        "confirm_field",
        "274.6",
        "274.6",
    )


def test_pen_marks_block_approval_until_a_person_answers_them(client, config) -> None:
    """ADR-0081: an invoice that passes every rule, with its total crossed out and a note drawn."""
    from documind.pipeline.process import process_bytes
    from documind.synth.invoice import make_invoice

    settings = ExtractionSettings(date_order="DMY")
    result = process_bytes(make_invoice(1000).pdf, settings, None).to_dict("i.pdf")
    result["source"]["text_layer_check"] |= {
        "pen_marks": {"total": "crossed"},
        "drawing_notes": ["ink"],
    }
    document, extraction = uuid.uuid4(), uuid.uuid4()
    with db.session_scope(config.database_url) as session:
        session.execute(
            text(
                "INSERT INTO documents (id, sha256, media_type, size_bytes, original_name) "
                "VALUES (:id, :sha, 'application/pdf', 1000, 'i.pdf')"
            ),
            {"id": document, "sha": result["source"]["sha256"]},
        )
        session.execute(
            text(
                "INSERT INTO extractions (id, document_id, config_sha256, status, action, result, "
                "attempts) VALUES (:id, :doc, :cfg, 'succeeded', 'human_review', "
                "CAST(:result AS JSONB), 1)"
            ),
            {"id": extraction, "doc": document, "cfg": "0" * 64, "result": json.dumps(result)},
        )
    url = f"/v1/extractions/{extraction}"
    x = client.get(url).json()
    assert x["review"]["blockers"] == ["pen_mark_unchecked:total", "drawing_notes_unchecked"]

    def approve(version: int, overrides: list[str]):
        body = {"expected_version": version, "reviewer": "ana", "overrides": overrides}
        return client.post(f"{url}/approve", json=body)

    # Ticking everything does not stand in for checking the value.
    refused = approve(x["version"], ["drawing_notes_unchecked", "pen_mark_unchecked:total"])
    assert refused.status_code == 422
    ticked = approve(x["version"], ["drawing_notes_unchecked"])
    assert (ticked.status_code, ticked.json()["detail"]) == (422, "pen_mark_unchecked:total")

    body = {"expected_version": x["version"], "reviewer": "ana", "confirm": True}
    x = client.patch(f"{url}/fields/total", json=body).json()
    assert x["review"]["blockers"] == ["drawing_notes_unchecked"]
    assert approve(x["version"], []).status_code == 422
    done = approve(x["version"], ["drawing_notes_unchecked"])  # looked at: no note needed
    assert done.status_code == 200 and done.json()["review_status"] == "approved"
    events = client.get(f"{url}/events").json()["events"]
    assert [e["new_value"] for e in events if e["action"] == "approve"] == [
        "drawing_notes_unchecked"
    ]
