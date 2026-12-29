"""Part B (ADR-0061): a tagger exported to ONNX runs without PyTorch and tags exactly as the
PyTorch model does. A tiny random LiLT is built per test run (the real tokenizer, random
weights), so nothing depends on a trained model. Skipped without the `train` extra."""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER = ROOT / "var/models/lilt-smoke"
NEEDED = ("torch", "transformers", "onnx")

pytestmark = pytest.mark.skipif(
    any(importlib.util.find_spec(m) is None for m in NEEDED)
    or not (TOKENIZER / "tokenizer.json").exists(),
    reason="needs the train extra and a LiLT tokenizer (scripts/train_lilt.py --smoke)",
)


def export_module():
    spec = importlib.util.spec_from_file_location("export_onnx", ROOT / "scripts/export_onnx.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory) -> Path:
    import torch
    from transformers import LiltConfig, LiltForTokenClassification

    out = tmp_path_factory.mktemp("tiny-lilt")
    for name in ("tokenizer.json", "tokenizer_config.json", "documind_tagger.json"):
        shutil.copy(TOKENIZER / name, out / name)
    torch.manual_seed(0)
    config = LiltConfig.from_pretrained(TOKENIZER)  # the smoke model's shape, fresh weights
    LiltForTokenClassification(config).eval().save_pretrained(out)
    exporter = export_module()
    exporter.export(out, out / "model.onnx")
    return out


def test_onnx_logits_and_tags_match_pytorch(model_dir) -> None:
    worst, differ, total = export_module().compare(model_dir, "model.onnx", 3)
    assert total > 100
    assert worst < 1e-3 and differ == 0


def test_the_proposals_are_the_same(model_dir) -> None:
    from documind.extraction.tokens import tokens_from_text_layer
    from documind.models.tagger import OnnxTagger, Tagger
    from documind.pdf.text_layer import read_pdf_page
    from documind.synth.invoice import make_invoice

    gray, words = read_pdf_page(make_invoice(5200).pdf, 0, 100)
    h, w = gray.shape
    tokens = tokens_from_text_layer(words, w, h)
    a = Tagger(model_dir).tag(tokens, w, h)
    b = OnnxTagger(model_dir).tag(tokens, w, h)
    assert a[0] == b[0]
    assert max(abs(x - y) for x, y in zip(a[1], b[1], strict=True)) < 1e-4


def test_a_stale_export_is_refused(model_dir, tmp_path) -> None:
    import json

    from documind.models.tagger import ONNX_CHECK, StaleExport, load, weights_sha256

    copy = tmp_path / "copy"
    shutil.copytree(model_dir, copy)
    (copy / ONNX_CHECK).write_text(json.dumps({"weights_sha256": weights_sha256(copy)}))
    assert type(load(str(copy))).__name__ == "OnnxTagger"
    (copy / ONNX_CHECK).write_text(json.dumps({"weights_sha256": "0" * 64}))  # other weights
    load.cache_clear()
    with pytest.raises(StaleExport):
        load(str(copy))


def test_the_onnx_tagger_never_imports_torch(model_dir, tmp_path) -> None:
    deployed = tmp_path / "deployed"  # what production gets: no PyTorch weights at all
    deployed.mkdir()
    for name in ("model.onnx", "tokenizer.json", "documind_tagger.json"):
        shutil.copy(model_dir / name, deployed / name)
    (deployed / "model.onnx.json").write_text('{"weights_sha256": null}')
    code = (
        "import sys\n"
        "from documind.domain.geometry import BBox\n"
        "from documind.extraction.tokens import Token\n"
        "from documind.models.tagger import load\n"
        f"t = load({str(deployed)!r})\n"
        "tokens = [Token('t0', 'Total', BBox(10, 10, 60, 30), 1.0, 'text_layer'),\n"
        "          Token('t1', '12.00', BBox(80, 10, 130, 30), 1.0, 'text_layer')]\n"
        "t.tag(tokens, 200, 100)\n"
        "assert type(t).__name__ == 'OnnxTagger'\n"
        "assert 'torch' not in sys.modules and 'transformers' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]
