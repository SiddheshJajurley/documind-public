"""Evaluation harness v0: metrics against hand-computed examples, the bootstrap, manifest
integrity, the frozen test split, and a smoke run on text-layer PDFs (no OCR engine needed)."""

import hashlib
import json

import pytest

from documind.evaluation.fields import anls, canonical, pool, score_field
from documind.evaluation.harness import ManifestError, SplitRefused, run_manifest
from documind.evaluation.manifests import canonical_sha256
from documind.evaluation.stats import bootstrap, rule_of_three
from documind.extraction.extract import ExtractionSettings
from documind.synth.invoice import make_invoice

DMY = ExtractionSettings(date_order="DMY")


def test_a_wrong_value_is_both_a_false_positive_and_a_false_negative() -> None:
    o = score_field("total", "100.00", "110.00")
    assert (o.tp, o.fp, o.fn, o.tn, o.wrong) == (0, 1, 1, 0, True)
    assert (score_field("total", None, "110.00").fn, score_field("total", "1", None).fp) == (1, 1)
    assert score_field("due_date", None, None).tn == 1


def test_hand_computed_precision_recall_f1() -> None:
    outcomes = [
        score_field("total", "1.00", "1.00"),  # TP
        score_field("total", "2.00", "2.00"),  # TP
        score_field("total", "3.00", "9.00"),  # FP + FN
        score_field("total", None, "4.00"),  # FN
    ]
    prf = pool(outcomes)
    assert (prf.tp, prf.fp, prf.fn) == (2, 1, 2)
    assert prf.precision == pytest.approx(2 / 3) and prf.recall == pytest.approx(1 / 2)
    assert prf.f1 == pytest.approx(2 * (2 / 3) * 0.5 / (2 / 3 + 0.5))
    assert prf.wrong_value_rate == pytest.approx(1 / 3)


def test_comparators_are_type_aware() -> None:
    assert canonical("money", "1,476.0") == canonical("money", "1476.00")
    assert canonical("id", "inv - 2024/0001") == canonical("id", "INV-2024/0001")
    assert canonical("date", "2026-10-05") == "2026-10-05"
    assert canonical("text", "Northwind  Paper co") == canonical("text", "northwind paper Co")
    assert anls("Nortwind Paper Co", "Northwind Paper Co") > 0.9
    assert anls("Daily Fresh", "Riverside Hardware") == 0.0  # below 0.5 counts as 0


def test_the_bootstrap_is_seeded_and_brackets_the_value() -> None:
    items = [1.0] * 80 + [0.0] * 20
    ci = bootstrap(items, lambda s: sum(s) / len(s))
    assert ci == bootstrap(items, lambda s: sum(s) / len(s))
    assert ci[0] < 0.8 < ci[1]
    assert rule_of_three(60) == pytest.approx(0.05)


def make_bench(tmp_path, seeds, split="dev"):
    """A tiny manifest of text-layer invoices under tmp_path/eval/manifests/."""
    (tmp_path / "eval" / "manifests").mkdir(parents=True)
    (tmp_path / "var").mkdir()
    lines = []
    for seed in seeds:
        invoice = make_invoice(seed)
        kv = invoice.key_values
        pdf = tmp_path / "var" / f"{seed}.pdf"
        pdf.write_bytes(invoice.pdf)

        def iso(d):
            return "-".join(reversed(d.split("/")))

        gold = {
            "fields": {
                "supplier_name": kv["supplier"],
                "document_number": kv["invoice_number"],
                "date": iso(kv["invoice_date"]),
                "due_date": iso(kv["due_date"]),
                "currency": "EUR",
                "subtotal": kv["subtotal"].replace(",", ""),
                "tax": kv["tax"].replace(",", ""),
                "total": kv["total"].replace(",", ""),
                "amount_paid": None,
            },
            "line_items": [{"amount": f"{i.amount:.2f}"} for i in invoice.items],
        }
        (tmp_path / "var" / f"{seed}.gold.json").write_text(json.dumps(gold))
        lines.append(
            {
                "id": f"inv-{seed}",
                "path": f"var/{seed}.pdf",
                "sha256": hashlib.sha256(invoice.pdf).hexdigest(),
                "split": split,
                "group": f"invoice-{seed}",
                "type": "invoice",
                "gold": f"var/{seed}.gold.json",
            }
        )
    manifest = tmp_path / "eval" / "manifests" / f"smoke-{split}.jsonl"
    manifest.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return manifest


def test_smoke_suite_on_text_pdfs_is_perfect_and_writes_both_reports(tmp_path) -> None:
    manifest = make_bench(tmp_path, range(100, 105))
    report = run_manifest(manifest, DMY, out=tmp_path / "report", workers=2)
    m = report.metrics()
    assert m["micro_f1"] == 1.0 and m["safety"]["accepted_with_a_wrong_field"] == 0
    assert m["line_items"]["documents_all_rows_exact"] == 5
    assert m["by_path"]["text_layer"]["documents"] == 5
    assert m["safety"]["upper_bound_95_if_zero"] == pytest.approx(3 / 5)
    saved = json.loads((tmp_path / "report.json").read_text())
    assert saved["meta"]["manifest_sha256"] == canonical_sha256(manifest)
    assert "Accepted with a wrong field: 0" in (tmp_path / "report.md").read_text()


def test_a_changed_document_stops_the_run(tmp_path) -> None:
    manifest = make_bench(tmp_path, [100])
    (tmp_path / "var" / "100.pdf").write_bytes(make_invoice(101).pdf)
    with pytest.raises(ManifestError, match="sha256"):
        run_manifest(manifest, DMY)


def test_the_test_split_needs_final_and_is_logged(tmp_path) -> None:
    manifest = make_bench(tmp_path, [100], split="test")
    with pytest.raises(SplitRefused):
        run_manifest(manifest, DMY)
    run_manifest(manifest, DMY, final=True)
    assert "--final smoke-test.jsonl" in (tmp_path / "var" / "eval-runs.log").read_text()


def test_a_wrong_accepted_value_is_counted_as_a_silent_error(tmp_path) -> None:
    manifest = make_bench(tmp_path, [100])
    gold_path = tmp_path / "var" / "100.gold.json"
    gold = json.loads(gold_path.read_text())
    gold["fields"]["supplier_name"] = "Someone Else Ltd"  # the gold disagrees with the page
    gold_path.write_text(json.dumps(gold))
    m = run_manifest(manifest, DMY).metrics()
    assert m["safety"]["accepted_with_a_wrong_field"] == 1
    assert m["fields"]["supplier_name"]["fp"] == 1 and m["fields"]["supplier_name"]["fn"] == 1


def test_bench_v0_dev_and_test_share_no_group() -> None:
    # Leakage check on the real manifests (skipped until scripts/make_bench_v0.py has run).
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "eval" / "manifests"
    dev, test = root / "bench-v0-dev.jsonl", root / "bench-v0-test.jsonl"
    if not (dev.exists() and test.exists()):
        pytest.skip("bench-v0 manifests not generated")

    def groups(path):
        return {json.loads(line)["group"] for line in path.read_text().splitlines()}

    assert not groups(dev) & groups(test)
    frozen = (root / "FROZEN").read_text().split()[0]
    assert frozen == canonical_sha256(test)


def test_calibration_metrics_on_a_known_set() -> None:
    from documind.evaluation.harness import _calibration

    pairs = [(0.99, True)] * 98 + [(0.99, False), (0.4, False)]
    c = _calibration(pairs, 0.9)
    assert c["fields"] == 100 and c["wrong"] == 2
    assert c["coverage"] == 0.99 and c["wrong_among_kept"] == 1
    assert c["auroc"] == 0.75  # (98 wins + 98 ties x 0.5) / 196 pairs
    assert _calibration([], 0.9) == {"fields": 0}
