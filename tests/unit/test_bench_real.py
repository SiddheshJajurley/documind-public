"""bench-real (ADR-0045): the conversion rules for public data, and the split integrity Phase 5
relies on. The datasets themselves are not needed except for the manifest checks (skipped
until scripts/make_bench_real.py has run)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from documind.evaluation.manifests import canonical_sha256

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "make_bench_real", ROOT / "scripts/make_bench_real.py"
)
real = importlib.util.module_from_spec(spec)
sys.modules["make_bench_real"] = real
spec.loader.exec_module(real)


@pytest.mark.parametrize(
    ("printed", "value"),
    [
        ("45,500", "45500.00"),
        ("23.000", "23000.00"),
        ("1,234,567", "1234567.00"),
        ("45.500,00", "45500.00"),
        ("Rp 12.000", "12000.00"),
        ("0", "0.00"),
        ("-5,000", "-5000.00"),
        ("12,5", None),  # not a rupiah format: never guessed
        ("1.50", None),
        ("120.00", None),
        ("60.000,50", None),  # rupiah have no cents
        (["1", "2"], None),
    ],
)
def test_rupiah_amounts(printed, value) -> None:
    assert real.rupiah(printed) == value


def test_cord_gold_scores_only_what_cord_labels() -> None:
    gt = {
        "gt_parse": {
            "menu": [{"nm": "TEA", "cnt": "2", "price": "28,000"}],
            "sub_total": {"subtotal_price": "28,000", "tax_price": "12,5"},
            "total": {"total_price": "28,000", "cashprice": "50,000"},
        }
    }
    gold = real.cord_gold(gt)
    assert gold["scored_fields"] == ["total", "subtotal"]  # the odd tax value is left out
    assert gold["fields"] == {"total": "28000.00", "subtotal": "28000.00"}
    assert gold["line_items"] == [
        {"description": "TEA", "quantity": 2, "unit_price": None, "amount": "28000.00"}
    ]


def test_fatura_values_are_cut_out_of_their_label_texts() -> None:
    annotation = {
        "SELLER_NAME": {"text": "Berg, Ward and Wright\nsecond line"},
        "NUMBER": {"text": "INVOICE # INV/78-64/532"},
        "DATE": {"text": "Invoice Date: 14-Apr-2022"},
        "DUE_DATE": {"text": "Due Date : 19-Mar-2002"},
        "SUB_TOTAL": {"text": "SUB_TOTAL : 1,885.25  USD"},
        "TAX": {"text": "TAX:VAT (3.22%):  28.51 USD"},
        "TOTAL": {"text": "BALANCE DUE : 870.74 $"},
        "TABLE": [[{"bbox": [[0, 0], [1, 1]]}]],
    }
    gold = real.fatura_gold(annotation)
    assert gold["fields"] == {
        "supplier_name": "Berg, Ward and Wright",
        "document_number": "INV/78-64/532",
        "date": "2022-04-14",
        "due_date": "2002-03-19",
        "currency": "USD",
        "subtotal": "1885.25",
        "tax": "28.51",  # the amount, not the rate
        "total": "870.74",
    }
    dollar = real.fatura_gold({"TOTAL": {"text": "TOTAL : 10.00 $"}})
    assert "currency" not in dollar["scored_fields"]  # "$" alone is not scored


def test_fatura_templates_never_cross_splits() -> None:
    t = real.fatura_templates()
    assert [len(t[s]) for s in ("train", "dev", "test")] == [30, 10, 10]
    assert not set(t["train"]) & set(t["dev"]) | set(t["train"]) & set(t["test"])
    assert not set(t["dev"]) & set(t["test"])
    assert t == real.fatura_templates()  # fixed seed


def _manifest(name: str) -> list[dict]:
    path = ROOT / "eval" / "manifests" / name
    if not path.exists():
        pytest.skip("bench-real not built (scripts/make_bench_real.py)")
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_bench_real_is_frozen_and_its_splits_share_nothing() -> None:
    dev, test = _manifest("bench-real-dev.jsonl"), _manifest("bench-real-test.jsonl")
    assert not {e["sha256"] for e in dev} & {e["sha256"] for e in test}
    fatura = {s: {e["group"] for e in m if e["group"] != "cord"} for s, m in
              (("dev", dev), ("test", test))}  # fmt: skip
    assert not fatura["dev"] & fatura["test"]
    train = {f"fatura-template-{t:02d}" for t in real.fatura_templates()["train"]}
    assert not train & (fatura["dev"] | fatura["test"])  # Phase 5 trains on none of them
    frozen = dict(
        reversed(line.split()) for line in (ROOT / "eval/manifests/FROZEN").read_text().splitlines()
    )
    digest = canonical_sha256(ROOT / "eval/manifests/bench-real-test.jsonl")
    assert frozen["bench-real-test.jsonl"] == digest


def test_cord_sub_items_with_a_price_are_rows() -> None:
    gt = {
        "gt_parse": {
            "menu": [
                {
                    "nm": "COFFEE",
                    "cnt": "1",
                    "price": "19.000",
                    "sub": {"nm": "Ice", "price": "1.000"},
                },
                {"nm": "TEA", "cnt": "1", "price": "17,000", "sub": {"nm": "100%"}},
            ],
            "total": {"total_price": "37,000"},
        }
    }
    rows = [(i["description"], i["amount"]) for i in real.cord_gold(gt)["line_items"]]
    assert rows == [("COFFEE", "19000.00"), ("Ice", "1000.00"), ("TEA", "17000.00")]
