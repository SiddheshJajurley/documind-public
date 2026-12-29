"""Export a trained tagger to ONNX, so production runs it without PyTorch (ADR-0061,
docs/ONNX_DESIGN.md). Needs the `train` extra (torch, transformers, onnx).

    python scripts/export_onnx.py var/models/lilt-smoke            # -> model.onnx beside it
    python scripts/export_onnx.py var/models/lilt-smoke --int8     # also model.int8.onnx

Checked before it counts: the tagger's own windows of PAGES synthetic invoice pages go through
PyTorch and ONNX Runtime; the logits must agree within TOLERANCE and every word's tag must be
the same. Otherwise nothing is left behind and the script fails. The int8 copy
(`onnxruntime.quantization.quantize_dynamic`) is measured, not trusted: its tag agreement is
printed, and production loads `model.onnx` only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

PAGES = 20
TOLERANCE = 1e-3
OPSET = 17


def pages(n: int):
    """Words with boxes from n synthetic invoices (their text layer): realistic layouts."""
    from documind.extraction.tokens import tokens_from_text_layer
    from documind.pdf.text_layer import read_pdf_page
    from documind.synth.invoice import make_invoice

    out = []
    for seed in range(9000, 9000 + n):
        gray, words = read_pdf_page(make_invoice(seed).pdf, 0, 100)
        h, w = gray.shape
        out.append((tokens_from_text_layer(words, w, h), w, h))
    return out


def log(message: str) -> None:
    print(f"{dt.datetime.now():%H:%M:%S} {message}", flush=True)


def export(directory: Path, target: Path) -> None:
    import torch
    from transformers import AutoTokenizer, LiltForTokenClassification

    class Named(torch.nn.Module):
        """LiLT's forward takes (input_ids, bbox, attention_mask): by position, the exporter
        would swap them. Named inputs fix the order."""

        def __init__(self, model) -> None:
            super().__init__()
            self.model = model

        def forward(self, input_ids, attention_mask, bbox):
            return self.model(input_ids=input_ids, attention_mask=attention_mask, bbox=bbox).logits

    model = LiltForTokenClassification.from_pretrained(directory).eval()
    tokenizer = AutoTokenizer.from_pretrained(directory)
    enc = tokenizer(["Total", "12.00"], boxes=[[0, 0, 10, 10]] * 2, return_tensors="pt")
    sequence = {1: "tokens"}
    torch.onnx.export(
        Named(model),
        (enc["input_ids"], enc["attention_mask"], enc["bbox"]),
        str(target),
        input_names=["input_ids", "attention_mask", "bbox"],
        output_names=["logits"],
        dynamic_axes={
            "input_ids": sequence,
            "attention_mask": sequence,
            "bbox": sequence,
            "logits": sequence,
        },  # fmt: skip
        opset_version=OPSET,
        dynamo=False,
    )


def compare(directory: Path, model_file: str, n: int) -> tuple[float, int, int]:
    """Largest logit difference, words tagged differently, words in all, over n pages."""
    import numpy as np
    import torch

    from documind.models.tagger import OnnxTagger, Tagger, normalize_box, windows

    reference = Tagger(directory)
    onnx = OnnxTagger(directory, model_file)
    worst, differ, total = 0.0, 0, 0
    for tokens, w, h in pages(n):
        words = [t.text for t in tokens]
        boxes = [normalize_box(t.box, w, h) for t in tokens]
        for start, end in windows(len(tokens)):
            ids, bbox, _ = onnx.encode(words[start:end], boxes[start:end])
            (logits,) = onnx.session.run(
                ["logits"], {"input_ids": ids, "attention_mask": np.ones_like(ids), "bbox": bbox}
            )
            with torch.no_grad():
                expected = reference.model(
                    input_ids=torch.from_numpy(ids), attention_mask=torch.ones_like(
                        torch.from_numpy(ids)), bbox=torch.from_numpy(bbox),
                ).logits.numpy()  # fmt: skip
            worst = max(worst, float(np.abs(logits - expected).max()))
        a, _ = reference.tag(tokens, w, h)
        b, _ = onnx.tag(tokens, w, h)
        differ += sum(x != y for x, y in zip(a, b, strict=True))
        total += len(a)
    return worst, differ, total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--int8", action="store_true", help="also write model.int8.onnx")
    parser.add_argument("--pages", type=int, default=PAGES)
    args = parser.parse_args()
    directory = args.directory

    candidate = directory / "model.onnx.candidate"
    log(f"exporting {directory}")
    export(directory, candidate)
    final = directory / "model.onnx"
    # The check loads "model.onnx" by name: put the candidate there, and remove it on failure.
    candidate.replace(final)
    try:
        worst, differ, total = compare(directory, "model.onnx", args.pages)
    except Exception:
        final.unlink(missing_ok=True)
        raise
    log(f"fp32: largest logit difference {worst:.2e}; tags differ on {differ} of {total} words")
    if worst > TOLERANCE or differ:
        final.unlink()
        log(f"FAILED: over {TOLERANCE} or tags differ; model.onnx removed")
        return 1
    from documind.models.tagger import ONNX_CHECK, weights_sha256

    check = {
        "weights_sha256": weights_sha256(directory),
        "pages_checked": args.pages,
        "largest_logit_difference": worst,
        "words_checked": total,
        "opset": OPSET,
        "exported": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    (directory / ONNX_CHECK).write_text(json.dumps(check, indent=1) + "\n", encoding="utf-8")
    log(f"model.onnx {final.stat().st_size / 1e6:.1f} MB, checked on {args.pages} pages")
    if args.int8:
        from onnxruntime.quantization import QuantType, quantize_dynamic

        int8 = directory / "model.int8.onnx"
        quantize_dynamic(str(final), str(int8), weight_type=QuantType.QInt8)
        worst, differ, total = compare(directory, "model.int8.onnx", args.pages)
        log(
            f"int8 (measured, not trusted): {int8.stat().st_size / 1e6:.1f} MB; largest logit"
            f" difference {worst:.2e}; tags differ on {differ} of {total} words"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
