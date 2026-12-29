"""The harness on bench-v1's gold format (Stage 6.3, docs/BENCH_V1_DESIGN.md): several documents
per file, document types, the widened accepted-wrong count, and the real manifests' integrity.
Small made-up manifests only: bench-v1's own files are never used to test the harness."""

import hashlib
import json
from pathlib import Path

import pytest

from documind.evaluation.fields import canonical
from documind.evaluation.harness import run_manifest
from documind.evaluation.manifests import canonical_sha256
from documind.extraction.extract import ExtractionSettings
from documind.synth.invoice import make_invoice
from documind.synth.multipage import _merge
from documind.synth.notes import make_credit_note, make_delivery_note
from documind.synth.other_documents import make_other

DMY = ExtractionSettings(date_order="DMY")
ROOT = Path(__file__).resolve().parents[2]


def invoice_doc(seed: int, pages=(1, 1)) -> dict:
    kv = make_invoice(seed).key_values
    d, m, y = kv["invoice_date"].split("/")
    return {
        "pages": list(pages),
        "kind": "invoice",
        "fields": {
            "supplier_name": kv["supplier"],
            "document_number": kv["invoice_number"],
            "date": f"{y}-{m}-{d}",
            "due_date": "-".join(reversed(kv["due_date"].split("/"))),
            "currency": "EUR",
            "subtotal": kv["subtotal"].replace(",", ""),
            "tax": kv["tax"].replace(",", ""),
            "total": kv["total"].replace(",", ""),
        },
        "line_items": [],
    }


def note_doc(note, pages) -> dict:
    items = [{"quantity": q, "amount": None} for q in note.quantities]
    return {"pages": list(pages), "kind": note.kind, "fields": note.gold, "line_items": items}


def manifest(tmp_path, files: list[tuple[str, bytes, dict]]) -> Path:
    (tmp_path / "eval" / "manifests").mkdir(parents=True)
    (tmp_path / "var").mkdir()
    lines = []
    for name, pdf, gold in files:
        (tmp_path / "var" / f"{name}.pdf").write_bytes(pdf)
        (tmp_path / "var" / f"{name}.gold.json").write_text(json.dumps(gold))
        lines.append(
            {
                "id": name,
                "path": f"var/{name}.pdf",
                "sha256": hashlib.sha256(pdf).hexdigest(),
                "split": "dev",
                "group": name.split("-")[0],
                "type": "mixed",
                "gold": f"var/{name}.gold.json",
            }
        )
    path = tmp_path / "eval" / "manifests" / "mini-dev.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return path


def metrics(tmp_path, files) -> dict:
    return run_manifest(manifest(tmp_path, files), DMY, workers=1, isolate=False).metrics()


def test_a_file_with_three_document_types_is_scored_per_document(tmp_path) -> None:
    credit, delivery = make_credit_note(70), make_delivery_note(71, with_total=True)
    pdf = _merge([make_invoice(72).pdf, credit.pdf, delivery.pdf])
    gold = {"documents": [invoice_doc(72), note_doc(credit, (2, 2)), note_doc(delivery, (3, 3))]}
    m = metrics(tmp_path, [("batch-1", pdf, gold)])
    assert m["documents"] == 3 and m["files"] == {
        "files": 1,
        "split_exact": 1,
        "documents_per_file_max": 3,
    }
    assert m["safety"]["accepted"] == 3 and m["safety"]["accepted_with_a_wrong_field"] == 0
    assert m["routing"] == {
        "credit_note": {"credit_note": 1},
        "delivery_note": {"delivery_note": 1},
        "invoice": {"invoice": 1},
    }
    assert m["fields"]["total_quantity"]["tp"] == 1
    assert m["fields"]["original_invoice_number"]["tp"] == 1


def test_a_wrong_split_counts_as_accepted_wrong(tmp_path) -> None:
    # The gold claims one document over two pages; the pipeline (rightly) finds two invoices.
    pdf = _merge([make_invoice(73).pdf, make_invoice(74).pdf])
    gold = {"documents": [invoice_doc(73, (1, 2))]}
    m = metrics(tmp_path, [("split-1", pdf, gold)])
    assert m["files"]["split_exact"] == 0
    assert m["safety"]["accepted_wrong_split"] == 2  # two results matching no gold document
    assert m["decisions"]["missing"] == 1  # the gold document no result covered


def test_a_wrong_type_and_a_wrong_quantity_count_as_accepted_wrong(tmp_path) -> None:
    wrong_type = invoice_doc(75) | {"kind": "receipt"}
    delivery = make_delivery_note(76, with_total=True)
    swapped = note_doc(delivery, (1, 1))
    swapped["line_items"] = list(reversed(swapped["line_items"]))
    m = metrics(
        tmp_path,
        [
            ("type-1", make_invoice(75).pdf, {"documents": [wrong_type]}),
            ("qty-1", delivery.pdf, {"documents": [swapped]}),
        ],
    )
    s = m["safety"]
    assert s["accepted_wrong_type"] == 1 and s["accepted_wrong_quantity"] == 1
    assert s["accepted_with_a_wrong_field"] == 2


def test_a_look_alike_is_scored_on_type_and_decision_only(tmp_path) -> None:
    gold = {"documents": [{"pages": [1, 1], "kind": "other", "fields": None, "line_items": []}]}
    m = metrics(tmp_path, [("other-1", make_other(77, "quotation"), gold)])
    assert m["routing"] == {"other": {"other": 1}}
    assert m["safety"]["look_alikes_accepted"] == 0 and m["safety"]["accepted"] == 0
    assert all(f["tp"] + f["fp"] + f["fn"] + f["tn"] == 0 for f in m["fields"].values())


def test_the_quantity_comparator() -> None:
    assert canonical("quantity", "1,203") == canonical("quantity", 1203) == "1203"


def _load(name: str) -> list[dict]:
    path = ROOT / "eval" / "manifests" / name
    if not path.exists():
        pytest.skip("bench-v1 manifests not generated (scripts/make_bench_v1.py)")
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_bench_v1_is_frozen_and_its_splits_share_nothing() -> None:
    dev, test = _load("bench-v1-dev.jsonl"), _load("bench-v1-test.jsonl")
    assert not {e["sha256"] for e in dev} & {e["sha256"] for e in test}
    assert not {e["id"] for e in dev} & {e["id"] for e in test}
    assert {e["layout"] for e in dev} == {"familiar"}  # held-out layouts: test only
    assert sum(e["layout"] == "heldout" for e in test) == 20
    frozen = dict(
        reversed(line.split())
        for line in (ROOT / "eval" / "manifests" / "FROZEN").read_text().splitlines()
    )
    digest = canonical_sha256(ROOT / "eval/manifests/bench-v1-test.jsonl")
    assert frozen["bench-v1-test.jsonl"] == digest


def test_a_verified_but_wrong_item_list_names_its_rows(tmp_path) -> None:
    invoice = make_invoice(78)
    rows = [{"description": i.description, "amount": f"{i.amount:.2f}"} for i in invoice.items]
    page_amount, rows[0]["amount"] = rows[0]["amount"], "1.23"  # the gold disagrees with row 1
    gold = {"documents": [invoice_doc(78) | {"line_items": rows}]}
    report = run_manifest(
        manifest(tmp_path, [("items-1", invoice.pdf, gold)]), DMY, workers=1, isolate=False
    )
    assert report.metrics()["safety"]["line_items_verified_but_wrong"] == 1
    [item] = report.items()
    assert item["status"] == "verified" and item["verified_but_wrong"]
    assert item["rows_missing"] == ["1.23"]
    assert [r["row"] for r in item["rows_extra"]] == [page_amount]
    assert item["rows_extra"][0]["description"] == invoice.items[0].description
    assert "Verified but wrong: `items-1`" in report.summary_markdown()
    assert report.to_dict()["items"] == [item]


def test_only_labelled_fields_are_scored(tmp_path) -> None:
    doc = invoice_doc(79)
    doc["fields"] = {"total": doc["fields"]["total"]}  # a dataset that labels the total only
    doc["scored_fields"] = ["total"]
    m = metrics(tmp_path, [("partial-1", make_invoice(79).pdf, {"documents": [doc]})])
    scored = {name for name, f in m["fields"].items() if f["tp"] + f["fp"] + f["fn"] + f["tn"]}
    assert scored == {"total"} and m["fields"]["total"]["tp"] == 1
    assert m["safety"]["accepted_with_a_wrong_field"] == 0  # the unlabelled date is not "wrong"
