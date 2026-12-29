"""Can a trained reader make receipts provable? Cross-fitted evidence (ADR-0067).

    python scripts/build_receipt_crossfit.py collect --half-a DIR --half-b DIR   # OCR + tagger
    python scripts/build_receipt_crossfit.py prove
    python scripts/build_receipt_crossfit.py smoke    # plumbing only, with var/models/lilt-smoke

On the GPU laptop, `export_training_data.py --halves` and `train_lilt.py` make two taggers: one
trained on CORD train half a, one on half b (`export_training_data.cord_half`). Here:

- **collect** reads every CORD train receipt through the full pipeline with the tagger in
  **check** mode, using the tagger that was **not** trained on that receipt. Its agreement with
  the rules' value is on the field (`model_agrees`, `model_disagrees`) and in the confidence
  features (`model:agrees`...). Cached next to the calibration cache, keyed by the two models.
- **prove** cross-validates a receipt-only confidence model on those rows, with and without the
  model's features, and asks ADR-0062's question: is there a threshold whose kept fields are at
  most 0.5% wrong, proven at 95%? It writes `var/crossfit/report.json`.

Never a dev or test split. The rules decide as before; only the evidence the confidence model
sees changes.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import random
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "var" / "crossfit" / "report.json"
STATE = ROOT / "var" / "crossfit" / "models.json"  # which two models the cache was read with
MODEL_FEATURES = ("model:agrees", "model:disagrees", "model:filled")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bc = _load("build_calibration", ROOT / "scripts" / "build_calibration.py")
export = _load("export_training_data", ROOT / "scripts" / "export_training_data.py")
bc.CORD_TRAIN = 800  # every CORD train receipt (ADR-0066 read them all)


def half_of_key(key: str) -> str:
    """The half of a calibration cache key, "cord-train-<part>-<index>"."""
    part, index = key.removeprefix("cord-train-").split("-")
    return export.cord_half(int(part), int(index))


def model_id(directory: Path) -> str:
    """What identifies a trained tagger: its record (metrics, data, seed) and its weights' size."""
    record = (directory / "documind_tagger.json").read_bytes()
    weights = sorted(p.name + str(p.stat().st_size) for p in directory.glob("model*"))
    return hashlib.sha256(record + "".join(weights).encode()).hexdigest()[:12]


def cache_name(half_a: Path, half_b: Path, smoke: bool = False) -> str:
    prefix = "cord_crossfit_smoke" if smoke else "cord_crossfit"
    return f"{prefix}-{model_id(half_a)}-{model_id(half_b)}"


def collect(half_a: Path, half_b: Path, limit: int | None = None, smoke: bool = False) -> str:
    """Each receipt read with the tagger that never saw it: half a's by the model trained on b."""
    readers = {"a": str(half_b.resolve()), "b": str(half_a.resolve())}
    docs = bc.cord_train_docs()[:limit]
    for d in docs:
        d["settings"] = replace(
            d["settings"], tagger_mode="check", tagger_path=readers[half_of_key(d["key"])]
        )
    name = cache_name(half_a, half_b, smoke)
    counts = {h: sum(half_of_key(d["key"]) == h for d in docs) for h in "ab"}
    bc.log(f"crossfit: {len(docs)} CORD train receipts (half a {counts['a']}, b {counts['b']})")
    bc.outputs(name, docs)
    if not smoke:  # `prove` reads the real collection's cache, never the smoke test's
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"cache": name, "half_a": str(half_a), "half_b": str(half_b)}))
    bc.log("crossfit: collected")
    return name


def rows(name: str) -> list:
    path = bc.CACHE / bc.setup_name() / "v2" / f"{name}.jsonl"
    cached = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        cached[record["key"]] = record["results"]
    out = []
    for doc in bc.cord_train_docs():
        for result in cached.get(doc["key"], [])[:1]:
            out += bc.rows_from_result(result, doc["fields"], doc["group"], "cord_crossfit")
    return [r for r in out if r[6] == "receipt_ocr"]


def cross_validated(feats, y, groups, seed: int) -> np.ndarray:
    from documind.calibration.model import Calibrator  # noqa: PLC0415

    unique = sorted(set(groups))
    random.Random(seed).shuffle(unique)
    fold_of = {g: k % 5 for k, g in enumerate(unique)}
    p = np.zeros(len(feats))
    for fold in range(5):
        train = [k for k, g in enumerate(groups) if fold_of[g] != fold]
        names, w = bc.fit_logistic([feats[k] for k in train], y[train])
        model = Calibrator(names, tuple(w), "cv", "cv")
        for k, g in enumerate(groups):
            if fold_of[g] == fold:
                p[k] = model.predict(feats[k])
    return p


def prove(name: str | None = None) -> dict:
    name = name or json.loads(STATE.read_text())["cache"]
    found = rows(name)
    y = np.array([r[1] for r in found])
    groups = [r[2] for r in found]
    with_model = [r[0] for r in found]
    without = [{k: v for k, v in f.items() if k not in MODEL_FEATURES} for f in with_model]
    agree = [f.get("model:agrees", 0.0) == 1.0 for f in with_model]
    report = {
        "cache": name,
        "receipt_fields": len(found),
        "wrong": int((y == 0).sum()),
        "model_agrees": {
            "fields": int(sum(agree)),
            "wrong": int(sum(a and t == 0 for a, t in zip(agree, y, strict=True))),
        },
        "runs": [],
    }
    for label, feats in (("without_model", without), ("with_model", with_model)):
        for seed in (7, 11, 13):
            p = cross_validated(feats, y, groups, seed)
            domain = bc.proven_thresholds(p, y, ["receipt_ocr"] * len(found), groups)
            report["runs"].append(
                {"features": label, "folds": seed, "auroc": bc.auroc(p, y), **domain["receipt_ocr"]}
            )
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("collect", "prove", "smoke"))
    parser.add_argument("--half-a", type=Path, default=ROOT / "var/models/lilt-half-a")
    parser.add_argument("--half-b", type=Path, default=ROOT / "var/models/lilt-half-b")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.half_a, args.half_b)
    elif args.command == "prove":
        prove()
    else:  # the plumbing, with the untrained smoke model as both halves: never a result
        smoke = ROOT / "var/models/lilt-smoke"
        name = collect(smoke, smoke, limit=6, smoke=True)
        prove(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
