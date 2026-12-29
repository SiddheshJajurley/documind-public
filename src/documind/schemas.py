"""The output schemas 1.0 (Stage 3.1, docs/PHASE3_DESIGN.md, ADR-0013 versioning).

One JSON document per processed file (`ProcessResult.to_dict`: what the CLI prints and the API
stores). Its `schema_id` follows the document type (Stage 3.5):

| schema_id | For | Contract beyond the shape |
|---|---|---|
| `invoice/1.3.0` | routed invoices | accepted ⇒ total, date and number present, |
| | | and no field under review |
| `receipt/1.3.0` | routed receipts | the same |
| `credit_note/1.2.0` | credit notes (Stage 6.2) | the same, plus the original invoice number |
| `delivery_note/1.2.0` | delivery notes (Stage 6.2) | accepted ⇒ date and number present, no |
| | | field under review, and at least one item, each with a quantity |
| `document/1.3.0` | `other` and `unknown` | **never accepted** |

The schemas are built here and snapshotted as JSON in `schemas/`
(`python -m documind.schemas` rewrites them); a test checks the snapshots match, and the
contract tests validate real outputs against them. Money and quantities are decimal strings,
dates ISO 8601, boxes normalized to the page.

Versioning (ADR-0013): adding an optional key is a minor version; removing, renaming or retyping
one is a major version.
"""

from __future__ import annotations

import json
from pathlib import Path

# 1.1.0: page range and part (6.1); 1.2.0: optional `tagger` (Phase 5); 1.3.0: optional
# `adjustments` (audit F-04). Earlier snapshots stay in schemas/ for results stored with them.
VERSION = "1.3.0"
SCHEMA_IDS = {
    "invoice": "invoice/1.3.0",
    "receipt": "receipt/1.3.0",
    # Stage 6.2 (ADR-0039): new types, so a version of their own (1.2.0: `adjustments`).
    "credit_note": "credit_note/1.2.0",
    "delivery_note": "delivery_note/1.2.0",
}
UNROUTED = "document/1.3.0"
SNAPSHOTS = Path(__file__).resolve().parents[2] / "schemas"

MONEY_FIELDS = ("subtotal", "tax", "total", "amount_paid")
DATE_FIELDS = ("date", "due_date")
TEXT_FIELDS = (
    "supplier_name",
    "document_number",
    "original_invoice_number",
    "order_reference",
    "delivery_address",
)
QUANTITY_FIELDS = ("total_quantity",)
FIELDS = ("supplier_name", "document_number", "date", "due_date", "currency", *MONEY_FIELDS)
# Fields only some document types have (Stage 6.2). Every type keeps the common fields, so the
# rules, the review page and the exports read every result the same way.
KIND_FIELDS = {
    "credit_note": ("original_invoice_number",),
    "delivery_note": ("order_reference", "delivery_address", "total_quantity"),
}
ALL_FIELDS = (*FIELDS, *dict.fromkeys(f for extra in KIND_FIELDS.values() for f in extra))
REQUIRED_WHEN_ACCEPTED = ("total", "date", "document_number")  # ExtractionSettings.required
# A credit note must say which invoice it credits; a delivery note has no amount to require.
REQUIRED_BY_KIND = {
    "credit_note": (*REQUIRED_WHEN_ACCEPTED, "original_invoice_number"),
    "delivery_note": ("date", "document_number"),
}


def fields_for(kind: str | None) -> tuple[str, ...]:
    return (*FIELDS, *KIND_FIELDS.get(kind or "", ()))


DECIMAL = {"type": "string", "pattern": r"^-?\d+(\.\d+)?$"}
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
CURRENCY = {"type": "string", "pattern": r"^[A-Z]{3}$"}
TEXT = {"type": "string", "minLength": 1}
STRINGS = {"type": "array", "items": {"type": "string"}}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [{"type": "null"}, schema]}


def _object(properties: dict, optional: tuple[str, ...] = (), extra: bool = False) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": extra,
    }


def _definitions(names: tuple[str, ...]) -> dict:
    box = _object({k: {"type": "number"} for k in ("x0", "y0", "x1", "y1")})
    evidence = _object(
        {
            "role": {"type": "string"},
            "text": {"type": "string"},
            "bbox": {"$ref": "#/$defs/box"},
            "ocr_agreement": {"type": "number", "minimum": 0, "maximum": 1},
            "read_by": {"type": "string"},
        }
    )
    candidate = _object(
        {
            "value": {},
            "raw_text": {"type": "string"},
            "label": {"type": "string"},
            "rule": {"type": "string"},
            "notes": STRINGS,
            "readings": {"type": "array"},
            "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
        }
    )

    def field(value: dict) -> dict:
        return _object(
            {
                "value": _nullable(value),
                "status": {"enum": ["extracted", "inferred", "missing", "conflict"]},
                "raw_text": _nullable({"type": "string"}),
                "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
                "resolution": _nullable({"type": "string"}),
                "derived_from": STRINGS,
                "rate": _nullable(DECIMAL),
                "notes": STRINGS,
                "candidates": {"type": "array", "items": {"$ref": "#/$defs/candidate"}},
                "confirmed_by": STRINGS,
                "confidence": _nullable({"type": "number", "minimum": 0, "maximum": 1}),
                "review": _object({"required": {"type": "boolean"}, "reasons": STRINGS}),
            }
        )

    types = {name: DECIMAL for name in MONEY_FIELDS} | {name: DATE for name in DATE_FIELDS}
    types |= {name: TEXT for name in TEXT_FIELDS} | {"currency": CURRENCY}
    types |= {name: DECIMAL for name in QUANTITY_FIELDS}
    return {
        "box": box,
        "evidence": evidence,
        "candidate": candidate,
        **{f"field_{name}": field(types[name]) for name in names},
    }


def build(schema_id: str) -> dict:
    kind = schema_id.split("/")[0]
    names = fields_for(kind)
    properties = {
        "schema_id": {"const": schema_id},
        "document_type": _object(
            {
                "kind": {"enum": [kind]} if kind != "document" else {"enum": ["other", "unknown"]},
                "invoice_points": {"type": "integer"},
                "receipt_points": {"type": "integer"},
                "signals": STRINGS,
                "other_title": _nullable({"type": "string"}),
            }
        ),
        "decision": _object(
            {
                "action": {"enum": ["accept", "human_review", "retake_photo"]},
                "reasons": STRINGS,
            }
        ),
        "fields": _object({name: {"$ref": f"#/$defs/field_{name}"} for name in names}),
        "llm": _nullable({"type": "object"}),
        # 1.2.0 (Phase 5, ADR-0047): what a trained tagger proposed and used, when one ran.
        "tagger": _nullable({"type": "object"}),
        # 1.3.0 (audit F-04): service charges (+) and discounts (-) R-ARITH-002 adds to the total.
        "adjustments": {
            "type": "array",
            "items": _object({"label": {"type": "string"}, "amount": DECIMAL}),
        },
        "tax_included": _nullable({"type": "boolean"}),
        "currency": _nullable({"type": "string"}),
        "line_items_status": {"enum": ["verified", "unverified", "absent"]},
        "item_reread": _nullable({"type": "object"}),
        "line_items": {
            "type": "array",
            "items": _object(
                {
                    "line": {"type": "integer", "minimum": 0},
                    "description": {"type": "string"},
                    "quantity": _nullable(DECIMAL),
                    "unit_price": _nullable(DECIMAL),
                    "amount": _nullable(DECIMAL),
                    "quantity_inferred": {"type": "boolean"},
                    "notes": STRINGS,
                    "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
                }
            ),
        },
        "validation": {
            "type": "array",
            "items": _object(
                {
                    "rule": {"type": "string", "pattern": r"^R-[A-Z]+-\d{3}$"},
                    "outcome": {"enum": ["pass", "fail", "unable_to_evaluate", "not_applicable"]},
                    "severity": {"enum": ["error", "warning"]},
                    "fields": STRINGS,
                    "message": {"type": "string"},
                    "observed": _nullable({"type": "string"}),
                    "expected": _nullable({"type": "string"}),
                }
            ),
        },
        "settings": _object(
            {"date_order": _nullable({"enum": ["DMY", "MDY"]}), "tolerance": DECIMAL}
        ),
        "source": _object(
            {
                "file": _nullable({"type": "string"}),
                "sha256": {"type": "string", "pattern": r"^[0-9a-f]{64}$"},
                "path": {"enum": ["text_layer", "scan_ocr", "photo", "mixed"]},
                "pages": {"type": "integer", "minimum": 1},
                "pages_ignored": {"type": "integer", "minimum": 0},
                "ocr": _nullable({"type": "string"}),
                "text_layer_check": _nullable({"type": "object"}),
                # 1.1.0 (Stage 6.1): the pages this result covers, and its place in the file.
                "page_from": {"type": "integer", "minimum": 1},
                "page_to": {"type": "integer", "minimum": 1},
                "part": {"type": "integer", "minimum": 0},
                "parts": {"type": "integer", "minimum": 1},
            },
            optional=("page_from", "page_to", "part", "parts"),
        ),
        "readability": _object(
            {
                "action": {"enum": ["accept", "human_review", "retake_photo"]},
                "reasons": STRINGS,
                "text_height_px": _nullable({"type": "number"}),
                "uncertain_examples": {"type": "array"},
            }
        ),
        "words": {
            "type": "array",
            "items": _object(
                {
                    "text": {"type": "string"},
                    "bbox": {"$ref": "#/$defs/box"},
                    "ocr_agreement": {"type": "number", "minimum": 0, "maximum": 1},
                    "read_by": {"type": "string"},
                }
            ),
        },
    }
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://documind.local/schemas/{schema_id.replace('/', '-')}.json",
        "title": f"DocuMind {schema_id}",
        **_object(properties, optional=("readability", "tagger", "adjustments")),
        "$defs": _definitions(names),
    }
    if kind == "document":
        # A document that is not a routed invoice or receipt is never accepted.
        schema["properties"]["decision"]["properties"]["action"] = {
            "enum": ["human_review", "retake_photo"]
        }
    else:
        # Accepted ⇒ the required values are there and no field is under review.
        required = REQUIRED_BY_KIND.get(kind, REQUIRED_WHEN_ACCEPTED)
        schema["if"] = {"properties": {"decision": {"properties": {"action": {"const": "accept"}}}}}
        schema["then"] = {
            "properties": {
                "fields": {
                    "properties": {
                        name: {
                            "properties": {
                                "value": {"not": {"type": "null"}} if name in required else {},
                                "review": {"properties": {"reasons": {"maxItems": 0}}},
                            }
                        }
                        for name in names
                    }
                }
            }
        }
        if kind == "delivery_note":
            # Accepted ⇒ the goods are listed, each with the quantity delivered.
            schema["then"]["properties"]["line_items"] = {
                "minItems": 1,
                "items": {"properties": {"quantity": {"not": {"type": "null"}}}},
            }
    return schema


def schema_id_for(kind: str | None) -> str:
    return SCHEMA_IDS.get(kind or "", UNROUTED)


def all_schemas() -> dict[str, dict]:
    return {sid: build(sid) for sid in (*SCHEMA_IDS.values(), UNROUTED)}


def snapshot_path(schema_id: str) -> Path:
    return SNAPSHOTS / f"{schema_id.replace('/', '-')}.json"


def write_snapshots() -> None:
    SNAPSHOTS.mkdir(exist_ok=True)
    for sid, schema in all_schemas().items():
        snapshot_path(sid).write_text(json.dumps(schema, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_snapshots()
