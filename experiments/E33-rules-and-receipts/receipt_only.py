"""E33 (ADR-0066): can a confidence model trained on receipt rows only prove a 0.5% bar?

Every CORD train receipt (needs them cached: see README), plus the other receipt rows the
calibration uses. Grouped 5-fold cross-validation with three fold splits. No OCR.
"""

import importlib.util
import random
from pathlib import Path

import numpy as np

from documind.calibration.model import Calibrator

ROOT = Path(__file__).resolve().parents[2]


def load_calibration():
    spec = importlib.util.spec_from_file_location("bc", ROOT / "scripts/build_calibration.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.CORD_TRAIN = 800
    return module


def cross_validated(bc, feats, y, groups, seed: int) -> np.ndarray:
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


def main() -> None:
    bc = load_calibration()
    rows = (
        bc.source_rows("scans", bc.scan_docs())
        + bc.source_rows("photos", bc.photo_docs())
        + bc.source_rows("bench_dev", bc.bench_docs())
        + bc.bench_v1_rows()
        + bc.source_rows("cord_train", bc.cord_train_docs())
    )
    rows = [r for r in rows if r[6] == "receipt_ocr"]
    feats = [r[0] for r in rows]
    y = np.array([r[1] for r in rows])
    groups = [r[2] for r in rows]
    print(len(rows), "receipt fields,", int((y == 0).sum()), "wrong")
    for seed in (7, 11, 13):
        p = cross_validated(bc, feats, y, groups, seed)
        result = bc.proven_thresholds(p, y, [r[6] for r in rows], groups)["receipt_ocr"]
        print("folds", seed, "AUROC", round(bc.auroc(p, y), 4), result)


if __name__ == "__main__":
    main()
