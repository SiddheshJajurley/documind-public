"""Speed and size of a tagger on this CPU: PyTorch, ONNX fp32 and ONNX int8 (ADR-0061).

    python scripts/onnx_speed.py var/models/lilt-base-untrained   # after export_onnx.py --int8
    python scripts/onnx_speed.py --prepare-base var/models/lilt-base-untrained

`--prepare-base` writes the *untrained* base LiLT (the pinned revision train_lilt.py starts
from, MIT licence) with a random tagging head into the directory: the real model size, for
speed only; its tags mean nothing. Then export it with `scripts/export_onnx.py DIR --int8`.

Timing: PAGES synthetic invoice pages, each tagged whole (all its windows), after one warm-up
page; median milliseconds per page and per window. Tag agreement of int8 with fp32 is
reported too. One line per runtime.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = 20


def log(message: str) -> None:
    print(f"{dt.datetime.now():%H:%M:%S} {message}", flush=True)


def prepare_base(out: Path) -> None:
    from transformers import AutoTokenizer, LiltForTokenClassification

    spec = importlib.util.spec_from_file_location("train", ROOT / "scripts" / "train_lilt.py")
    train = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(train)
    from documind.models.tagger import LABELS, META

    log(f"downloading {train.BASE} at {train.REVISION}")
    model = LiltForTokenClassification.from_pretrained(
        train.BASE, revision=train.REVISION, num_labels=len(LABELS)
    )
    tokenizer = AutoTokenizer.from_pretrained(train.BASE, revision=train.REVISION)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out)
    tokenizer.save_pretrained(out)
    meta = {"labels": list(LABELS), "base": train.BASE, "revision": train.REVISION,
            "untrained": True, "note": "random tagging head: for speed and size only"}  # fmt: skip
    (out / META).write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    log(f"wrote {out}")


def timed(tagger, pages) -> tuple[float, float, list[list[str]]]:
    from documind.models.tagger import windows

    tokens, w, h = pages[0]
    tagger.tag(tokens, w, h)  # warm-up
    per_page, per_window, tags = [], [], []
    for tokens, w, h in pages:
        t0 = time.perf_counter()
        tags.append(tagger.tag(tokens, w, h)[0])
        ms = 1000 * (time.perf_counter() - t0)
        per_page.append(ms)
        per_window.append(ms / len(windows(len(tokens))))
    return statistics.median(per_page), statistics.median(per_window), tags


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--prepare-base", action="store_true")
    args = parser.parse_args()
    if args.prepare_base:
        prepare_base(args.directory)
        return 0

    spec = importlib.util.spec_from_file_location("export", ROOT / "scripts" / "export_onnx.py")
    export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export)
    from documind.models.tagger import OnnxTagger, Tagger

    pages = export.pages(PAGES)
    words = sum(len(t) for t, _, _ in pages)
    log(f"{PAGES} pages, {words} words")
    results = {}
    runtimes = [("pytorch", lambda: Tagger(args.directory), "model.safetensors"),
                ("onnx fp32", lambda: OnnxTagger(args.directory), "model.onnx"),
                ("onnx int8", lambda: OnnxTagger(args.directory, "model.int8.onnx"),
                 "model.int8.onnx")]  # fmt: skip
    for name, make, file in runtimes:
        if not (args.directory / file).exists():
            log(f"{name}: {file} missing, skipped")
            continue
        page_ms, window_ms, tags = timed(make(), pages)
        results[name] = tags
        size = (args.directory / file).stat().st_size / 1e6
        log(
            f"{name}: {size:.0f} MB, median {page_ms:.0f} ms per page,"
            f" {window_ms:.0f} ms per window"
        )
    if "onnx fp32" in results and "onnx int8" in results:
        a = [t for page in results["onnx fp32"] for t in page]
        b = [t for page in results["onnx int8"] for t in page]
        same = sum(x == y for x, y in zip(a, b, strict=True))
        log(f"int8 tags equal to fp32 on {same} of {len(a)} words ({same / len(a):.1%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
