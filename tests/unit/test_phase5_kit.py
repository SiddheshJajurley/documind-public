"""Phase 5 kit (docs/PHASE5_KIT.md, ADR-0047): the tagger's word-to-field aggregation (pure Python),
and, when the `train` extra is installed, a plumbing run: export, 2 training steps on a tiny model,
load it, and extract with it. The smoke model learns nothing: only the code is tested."""

import datetime as dt
import importlib.util
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from documind.domain.geometry import BBox
from documind.extraction.tokens import Token
from documind.models.tagger import aggregate, normalize_box, windows

ROOT = Path(__file__).resolve().parents[2]


def tokens(*words: str) -> list[Token]:
    out, x = [], 0.0
    for k, w in enumerate(words):
        out.append(Token(f"t{k}", w, BBox(x, 0, x + 10 * len(w), 12), 1.0, "text_layer"))
        x += 10 * len(w) + 6
    return out


def test_tags_become_fields_parsed_like_the_rules() -> None:
    t = tokens("Acme", "Ltd", "INV-77", "03-Mar-2026", "TOTAL", "1,234.50", "45.00")
    tags = ["SUPPLIER", "SUPPLIER", "DOC_NUMBER", "DATE", "O", "TOTAL", "TOTAL"]
    probs = [0.9, 0.8, 0.95, 0.9, 0.99, 0.97, 0.6]
    got = aggregate(t, tags, probs, "DMY")
    assert got["supplier_name"].value == "Acme Ltd"
    assert got["document_number"].value == "INV-77"
    assert got["date"].value == dt.date(2026, 3, 3)
    assert got["total"].value == Decimal("1234.50")  # the more probable of the two
    assert [x.text for x in got["total"].tokens] == ["1,234.50"]


def test_unsure_or_unparseable_words_propose_nothing() -> None:
    t = tokens("TOTAL", "abc", "12.00")
    got = aggregate(t, ["TOTAL", "TOTAL", "TOTAL"], [0.9, 0.9, 0.3], None)
    assert "total" not in got  # "TOTAL" and "abc" are not amounts; 12.00 is below 0.5
    assert aggregate(t, ["O", "O", "O"], [0.99] * 3, None) == {}


def test_boxes_and_windows() -> None:
    assert normalize_box(BBox(0, 0, 300, 50), 600, 100) == [0, 0, 500, 500]
    assert windows(100) == [(0, 100)]
    spans = windows(400, size=160, overlap=32)
    assert spans[0] == (0, 160) and spans[-1][1] == 400
    assert all(b[0] < a[1] for a, b in zip(spans, spans[1:], strict=False))  # overlapping


def test_export_tags_cord_value_words_not_key_words() -> None:
    spec = importlib.util.spec_from_file_location(
        "export", ROOT / "scripts/export_training_data.py"
    )
    export = importlib.util.module_from_spec(spec)
    sys.modules["export"] = export
    spec.loader.exec_module(export)
    words = [{"text": "B", "box": [50, 0, 60, 10]}, {"text": "A", "box": [0, 1, 10, 11]},
             {"text": "C", "box": [0, 40, 10, 50]}]  # fmt: skip
    assert [w["text"] for w in export.reading_order(words)] == ["A", "B", "C"]
    assert export.norm([0, 0, 432, 648], 864, 1296) == [0, 0, 500, 500]


@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="needs the train extra")
def test_export_train_load_and_extract_end_to_end() -> None:
    if not (ROOT / "var/datasets/cord-v2/validation.parquet").exists():
        pytest.skip("CORD not downloaded (scripts/fetch_datasets.py)")
    for script in ("export_training_data.py", "train_lilt.py"):
        done = subprocess.run(
            [sys.executable, f"scripts/{script}", "--smoke"], cwd=ROOT, capture_output=True
        )
        assert done.returncode == 0, done.stderr.decode()[-800:]
    from documind.extraction.extract import ExtractionSettings
    from documind.pipeline.process import process_bytes
    from documind.synth.invoice import make_invoice

    settings = ExtractionSettings(
        date_order="DMY",
        today=dt.date(2026, 12, 31),
        tagger_path=str(ROOT / "var/models/lilt-smoke"),
        tagger_mode="check",
    )
    out = process_bytes(make_invoice(5200).pdf, settings, None, verify_text_layer=False)
    result = out.to_dict("x.pdf")
    assert result["tagger"]["model"].endswith("lilt-smoke")
    assert result["schema_id"] == "invoice/1.3.0"
