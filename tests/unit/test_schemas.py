"""Output schemas 1.0 (Stage 3.1): the snapshots match the builder, they are valid JSON Schema,
real outputs validate against the schema their `schema_id` names, and the contracts hold
(an accepted invoice has its required values; an unrouted document is never accepted)."""

import copy
import datetime as dt
import json

import pytest
from jsonschema import Draft202012Validator

from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import process_bytes
from documind.schemas import all_schemas, build, snapshot_path
from documind.synth.invoice import make_invoice
from documind.synth.other_documents import OTHER_KINDS, make_other
from documind.synth.receipt import make_receipt

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def output(pdf: bytes) -> dict:
    return process_bytes(pdf, SETTINGS, None).to_dict("file.pdf")


def errors(out: dict) -> list[str]:
    validator = Draft202012Validator(build(out["schema_id"]))
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(out)]


@pytest.mark.parametrize("schema_id", list(all_schemas()))
def test_the_snapshot_matches_the_builder_and_is_valid_json_schema(schema_id) -> None:
    schema = build(schema_id)
    Draft202012Validator.check_schema(schema)
    on_disk = json.loads(snapshot_path(schema_id).read_text(encoding="utf-8"))
    assert on_disk == schema, "run: python -m documind.schemas"


@pytest.mark.parametrize("seed", [1000, 1001, 3000])
def test_an_invoice_validates_as_invoice_1_1_0(seed) -> None:
    out = output(make_invoice(seed).pdf)
    assert out["schema_id"] == "invoice/1.3.0" and out["decision"]["action"] == "accept"
    assert errors(out) == []


@pytest.mark.parametrize("seed", [300, 305])
def test_a_receipt_validates_as_receipt_1_1_0(seed) -> None:
    out = output(make_receipt(seed).pdf)
    assert out["schema_id"] == "receipt/1.3.0"
    assert errors(out) == []


@pytest.mark.parametrize("kind", list(OTHER_KINDS))
def test_a_look_alike_is_unrouted_and_never_accepted(kind) -> None:
    out = output(make_other(4000, kind))
    assert out["schema_id"] == "document/1.3.0" and out["document_type"]["kind"] == "other"
    assert out["decision"]["action"] == "human_review"
    assert (
        f"document_type_other:{out['document_type']['other_title']}" in out["decision"]["reasons"]
    )
    assert errors(out) == []


def test_the_contract_rejects_an_accepted_invoice_without_a_total() -> None:
    out = output(make_invoice(1000).pdf)
    broken = copy.deepcopy(out)
    broken["fields"]["total"]["value"] = None
    assert any("total" in e for e in errors(broken))


def test_the_contract_rejects_an_accepted_unrouted_document() -> None:
    out = output(make_other(4000, "quotation"))
    out["decision"]["action"] = "accept"
    assert errors(out)


def test_the_contract_rejects_a_float_amount() -> None:
    out = output(make_invoice(1000).pdf)
    out["fields"]["total"]["value"] = 12.5
    assert errors(out)
