"""Calibrated field confidence: features, the model, and applying it. Design:
docs/CALIBRATION_DESIGN.md.

**Logistic regression**, written here so every step can be read: p = 1 / (1 + exp(-(w . x))).
The weights minimise the log loss plus an L2 penalty, found by Newton's method (iteratively
reweighted least squares): each step solves (X^T S X + lambda I) dw = X^T (y - p) - lambda w,
with S = diag(p (1 - p)). A dozen steps converge on data this size.

**Isotonic regression** (pool-adjacent-violators) is here as the comparison: a non-decreasing
step function of one score, fitted to the labels.

The fitted model is a JSON file (`field_confidence.json` next to this module), rebuilt by
scripts/build_calibration.py from the dev data only, never edited by hand.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from documind.extraction.model import Field, Status

MODEL_PATH = Path(__file__).with_name("field_confidence.json")
FIELDS = (
    "supplier_name",
    "document_number",
    "date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "amount_paid",
    # E32 (Stage 6.2 types): without these, the new fields all shared one baseline.
    "original_invoice_number",
    "order_reference",
    "delivery_address",
    "total_quantity",
)
# The document type (invoice is the baseline): the same field can behave differently on another.
KINDS = ("receipt", "credit_note", "delivery_note", "other", "unknown")
UNCERTAIN_METHODS = ("best_confidence", "medoid", "single_view", "recovered", "reread")
CONFIRMING = (
    "R-ARITH-001",
    "R-ARITH-002",
    "R-ARITH-003",
    "R-TAX-001",
    "R-DATE-003",
    "R-QTY-002",  # E32: delivered quantities add up to the total quantity
)
NOTES = (
    "no_decimal_separator",
    "decimal_point_restored",
    "label_read_approximately",
    "ambiguous_amount",
    "chosen_by_layout",
)


def field_features(f: Field, page: dict) -> dict[str, float]:
    """The features of one field with a value. `page`: reading facts shared by the page's
    fields (see `page_features`)."""
    values = [e for e in f.evidence if e.role == "value"]
    agreements = [e.agreement for e in values] or [0.0]
    seen = [getattr(e, "seen_agreement", 1.0) for e in values] or [0.0]
    engines = {getattr(e, "engine", "") for e in values}
    methods = {e.method for e in values}
    x = {
        "bias": 1.0,
        "agreement_min": min(agreements),
        "agreement_mean": sum(agreements) / len(agreements),
        # ADR-0062: agreement among the views that read the value (a view that missed it
        # abstains), and the second OCR engine's say.
        "seen_min": min(seen),
        "seen_mean": sum(seen) / len(seen),
        "engine_disagrees": float("disagree" in engines),
        "engine_missed": float("missed" in engines),
        "uncertain_method": float(bool(methods & set(UNCERTAIN_METHODS))),
        "text_layer": float(methods == {"text_layer"}),
        "inferred": float(f.status == Status.INFERRED),
        "failed_rules": float(sum(r.startswith("failed:") for r in f.review_reasons)),
        "confirmed_any": float(bool(f.confirmed_by)),
    }
    for rule in CONFIRMING:
        x[f"confirmed:{rule}"] = float(rule in f.confirmed_by)
    for note in NOTES:
        x[f"note:{note}"] = float(note in f.notes)
    # ADR-0067: what the trained tagger said about this value, when it ran (check mode). The
    # rule-based model in use has no weights for these, so they change nothing until a model
    # is trained on cross-fitted rows.
    x["model:agrees"] = float("model_agrees" in f.notes)
    x["model:disagrees"] = float("model_disagrees" in f.notes)
    x["model:filled"] = float("proposed_by_model" in f.notes)
    for name in FIELDS:
        x[f"field:{name}"] = float(f.name == name)
    return x | page


def page_features(
    readability, words_methods: Sequence[str], kind: str | None = None
) -> dict[str, float]:
    """Facts about the whole page: how it was read, how readable it looked, and (E32) the
    document's type."""
    text_layer = bool(words_methods) and all(m == "text_layer" for m in words_methods)
    numeric = readability.numeric_words if readability else 0
    uncertain = readability.uncertain_numeric_words if readability else 0
    height = readability.text_height_px if readability and readability.text_height_px else 0.0
    return {
        f"domain:{domain_of(kind, text_layer)}": 1.0,
        "page:text_layer": float(text_layer),
        "page:uncertain_share": uncertain / numeric if numeric else 0.0,
        "page:small_text": float(0 < height < 12),
        "page:review_verdict": float(bool(readability) and readability.action.value != "accept"),
    } | {f"kind:{k}": float(kind == k) for k in KINDS}


DOMAINS = ("text_layer", "invoice_ocr", "receipt_ocr", "other_ocr")


def domain_of(kind: str | None, text_layer: bool) -> str:
    """Where a field's confidence is judged (ADR-0062): an exact text layer, or OCR of an
    invoice (credit and delivery notes too), of a receipt, or of anything else."""
    if text_layer:
        return "text_layer"
    if kind == "receipt":
        return "receipt_ocr"
    if kind in ("invoice", "credit_note", "delivery_note"):
        return "invoice_ocr"
    return "other_ocr"


@dataclass(frozen=True)
class Calibrator:
    names: tuple[str, ...]
    weights: tuple[float, ...]
    version: str
    trained_on: str  # a short description and hash of the training rows
    # Per domain (ADR-0062): the lowest confidence a field may have and still count, learned so
    # that at most 0.5% of kept fields are wrong, proven at 95% confidence; None when the
    # domain's data do not prove it (its fields always go to review). None as a whole: a
    # calibrator built before ADR-0062, where the setting alone applies.
    thresholds: dict[str, float | None] | None = None

    def predict(self, features: dict[str, float]) -> float:
        z = sum(w * features.get(n, 0.0) for n, w in zip(self.names, self.weights, strict=True))
        return 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, z))))

    def to_json(self) -> str:
        raw = {
            "version": self.version,
            "trained_on": self.trained_on,
            "weights": dict(zip(self.names, self.weights, strict=True)),
        }
        if self.thresholds is not None:
            raw["thresholds"] = self.thresholds
        return json.dumps(raw, indent=1)

    @classmethod
    def from_json(cls, text: str) -> Calibrator:
        raw = json.loads(text)
        names = tuple(raw["weights"])
        return cls(
            names,
            tuple(raw["weights"][n] for n in names),
            raw["version"],
            raw["trained_on"],
            raw.get("thresholds"),
        )


def fit_logistic(
    rows: Sequence[dict[str, float]], labels: Sequence[int], l2: float = 1.0, steps: int = 25
) -> tuple[tuple[str, ...], np.ndarray]:
    """L2-regularised logistic regression by Newton's method. The bias is not penalised."""
    names = tuple(sorted({k for r in rows for k in r}))
    X = np.array([[r.get(n, 0.0) for n in names] for r in rows], dtype=float)
    y = np.asarray(labels, dtype=float)
    penalty = np.full(len(names), l2)
    penalty[names.index("bias")] = 1e-6
    w = np.zeros(len(names))
    for _ in range(steps):
        p = 1.0 / (1.0 + np.exp(-np.clip(X @ w, -35, 35)))
        gradient = X.T @ (y - p) - penalty * w
        hessian = X.T @ (X * (p * (1 - p))[:, None]) + np.diag(penalty)
        step = np.linalg.solve(hessian, gradient)
        w += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return names, w


def fit_isotonic(scores: Sequence[float], labels: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
    """Pool-adjacent-violators: returns (thresholds, values) of a non-decreasing step function."""
    order = np.argsort(scores)
    s = np.asarray(scores, dtype=float)[order]
    y = np.asarray(labels, dtype=float)[order]
    merged: list[list[float]] = []  # [sum of labels, count, highest score in the block]
    for k in range(len(s)):
        merged.append([y[k], 1.0, s[k]])
        while len(merged) > 1 and merged[-2][0] / merged[-2][1] > merged[-1][0] / merged[-1][1]:
            total, count, top = merged.pop()
            merged[-1][0] += total
            merged[-1][1] += count
            merged[-1][2] = max(merged[-1][2], top)
    return np.array([m[2] for m in merged]), np.array([m[0] / m[1] for m in merged])


def apply_isotonic(model: tuple[np.ndarray, np.ndarray], score: float) -> float:
    thresholds, values = model
    k = int(np.searchsorted(thresholds, score, side="left"))
    return float(values[min(k, len(values) - 1)])


@lru_cache(maxsize=1)
def default_calibrator() -> Calibrator | None:
    """The shipped calibrator, or None if it has not been built yet."""
    if not MODEL_PATH.is_file():
        return None
    return Calibrator.from_json(MODEL_PATH.read_text(encoding="utf-8"))
