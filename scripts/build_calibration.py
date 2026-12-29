"""Build the field-confidence calibrator (experiment E24; real data and domains: ADR-0062).

    python scripts/build_calibration.py

Design: docs/CALIBRATION_DESIGN.md. Steps:
1. Collect every extracted field (a value was output) with its features and a label (right or
   wrong against the gold). Every document goes through the full pipeline with the **default OCR
   setup** (DOCUMIND_OCR, DOCUMIND_OCR_VOTER_WEIGHT), since the features (view agreement, how a
   word was read) depend on it; outputs are cached in var/calibration/<setup>/:
   - scans: the E15 invoices (seeds 100-109) under its six damage types, as image-only PDFs;
   - photos: the E25 receipt photos (seeds 300-307, eight scenarios, both receipt layouts);
   - bench-v0 **dev** (60 documents);
   - bench-v1 **dev** (E32, 190 files, 213 documents: credit and delivery notes, multi-page
     files, batches, look-alikes, hostile layers), each file through `process_all`, results
     matched to the gold documents by page range. **Without its hostile files** (E32, your
     decision 2026-10-28): a tampered text layer is consistent by design (the amounts even add
     up), so no reading feature can see it; the text-layer cross-check catches it, after
     confidence is computed. Kept in, they made invoices miss the 0.5% target at any threshold.
   - **real train documents** (ADR-0062): 300 CORD **train** receipts (gold from CORD's
     labels, `make_bench_real.cord_gold`) and 120 FATURA **train** invoices (4 per train
     template, `make_bench_real.fatura_gold`). Never the dev or test splits.
   Neither frozen test split is ever read (bench-v1 test holds the held-out layouts).
   Each result keeps the features the confidence model scored at run time
   (`Extraction.confidence_features`), so training and production see the same features.
   Cached per document in var/calibration/<setup>/v2/*.jsonl (resumable, one log line each).
2. Grouped 5-fold cross-validation (one receipt or invoice, all its copies, in one fold):
   reliability table, ECE, Brier, AUROC and risk-coverage, compared with the plain rule
   ("confirmed by a rule, or every OCR view agreed"), with bootstrap 95% intervals.
3. Per domain (text layer; OCR of an invoice, a receipt, anything else): the lowest
   threshold whose kept fields, on the cross-validated predictions, are at most 0.5% wrong
   **proven at 95%** (the exact binomial upper bound, 3/n when none is wrong). A domain without
   that proof gets None: its fields always go to review (ADR-0062).
4. Fit on all rows and write src/documind/calibration/field_confidence.json.
Report: experiments/E24-calibration/output/report.json (E32 adds per-type numbers).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from documind.calibration.model import (
    DOMAINS,
    MODEL_PATH,
    Calibrator,
    fit_isotonic,
    fit_logistic,
)
from documind.evaluation.fields import score_field
from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import LazyEngine, ocr_setup_id, process_all

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "experiments" / "E24-calibration" / "output"
CACHE = ROOT / "var" / "calibration"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


e18 = _load("e18", ROOT / "experiments" / "E18-field-extraction" / "run.py")
e25 = _load("e25", ROOT / "experiments" / "E25-ocr-bakeoff" / "run.py")
bench = _load("make_bench_v0", ROOT / "scripts" / "make_bench_v0.py")
real = _load("make_bench_real", ROOT / "scripts" / "make_bench_real.py")


def setup_name() -> str:
    return ocr_setup_id()


def log(message: str) -> None:
    print(f"{dt.datetime.now():%H:%M:%S} {message}", flush=True)


def outputs(name: str, docs: list[dict]) -> dict[str, list[dict]]:
    """Each document's results through the full pipeline with the default OCR setup: the JSON
    output, the confidence features and the domain. Cached one line per document, so an
    interrupted run resumes; three documents at a time."""
    path = CACHE / setup_name() / "v2" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line:
                record = json.loads(line)
                done[record["key"]] = record["results"]
    todo = [d for d in docs if d["key"] not in done]
    if todo:
        engine = LazyEngine()
        started, count = dt.datetime.now(), 0

        def run(d: dict) -> tuple[str, list[dict]]:
            results = process_all(d["data"], d.get("settings", e18.SETTINGS), engine)
            return d["key"], [
                {
                    "out": r.to_dict(),
                    "features": r.extraction.confidence_features or {},
                    "domain": r.extraction.confidence_domain,
                }
                for r in results
            ]

        try:
            with ThreadPoolExecutor(3) as pool, path.open("a", encoding="utf-8") as f:
                futures = [pool.submit(run, d) for d in todo]
                for future in as_completed(futures):
                    try:
                        key, results = future.result()
                    except Exception as e:  # noqa: BLE001 - a failed document is retried later
                        log(f"{name}: skipped one ({e})")
                        continue
                    f.write(json.dumps({"key": key, "results": results}, default=str) + "\n")
                    f.flush()
                    done[key] = results
                    count += 1
                    left = (dt.datetime.now() - started) / count * (len(todo) - count)
                    log(f"{name} [{count}/{len(todo)}] {key} | about {left.seconds // 60} min left")
        finally:
            engine.close()
    return done


def rows_from_result(result: dict, gold: dict, group: str, source: str) -> list:
    """(features, right?, group, source, field, document type, domain) per field with a value
    that the gold scores."""
    out = result["out"]
    kind = (out.get("document_type") or {}).get("kind")
    rows = []
    for name, features in result["features"].items():
        if name not in gold:
            continue
        outcome = score_field(name, out["fields"][name]["value"], gold[name])
        rows.append((features, int(outcome.tp == 1), group, source, name, kind, result["domain"]))
    return rows


def scan_docs() -> list[dict]:
    return [
        {
            "key": f"invoice-{seed}-{condition}",
            "group": f"invoice-{seed}",
            "data": bench.scan_pdf(seed, condition),
            "fields": {
                k: (str(v) if v is not None else None)
                for k, v in e18.truth_of_invoice(seed).items()
            },
        }
        for condition in e18.E15_CONDITIONS
        for seed in range(100, 110)
    ]


def photo_docs() -> list[dict]:
    return [
        {**d, "key": d["id"], "group": "receipt-" + d["id"].rsplit("-", 1)[1]}
        for d in e25.documents()
        if d["layout"] != "bench"
    ]


def bench_docs() -> list[dict]:
    docs = []
    manifest = ROOT / "eval" / "manifests" / "bench-v0-dev.jsonl"
    for line in manifest.read_text().splitlines():
        entry = json.loads(line)
        docs.append(
            {
                "key": entry["id"],
                "group": entry["group"],
                "data": (ROOT / entry["path"]).read_bytes(),
                "fields": json.loads((ROOT / entry["gold"]).read_text())["fields"],
            }
        )
    return docs


CORD_TRAIN = 300  # receipts, sampled with a fixed seed from CORD's 800 train receipts
FATURA_PER_TEMPLATE = 4  # invoices per FATURA train template (30 templates)
CORD_SETTINGS = ExtractionSettings(
    date_order="DMY", decimal_hint="none", today=dt.date(2026, 12, 31)
)  # as bench-real gives CORD: whole-rupiah amounts


def cord_train_docs() -> list[dict]:
    import glob
    import io

    import pyarrow.parquet as pq
    from PIL import Image

    rows = []
    for path in sorted(glob.glob(str(ROOT / "var/datasets/cord-v2/train-*.parquet"))):
        table = pq.read_table(path, columns=["image", "ground_truth"]).to_pylist()
        rows += [(f"cord-{Path(path).stem}-{k:03d}", r) for k, r in enumerate(table)]
    random.Random(20261106).shuffle(rows)
    docs = []
    for key, row in rows:
        if len(docs) == CORD_TRAIN:
            break
        try:
            gold = real.cord_gold(json.loads(row["ground_truth"]))
        except (AttributeError, TypeError):
            # A few train receipts give a field as a list (two subtotal blocks): the gold
            # builder, written for dev and test, cannot read them safely. Skipped, not guessed.
            log(f"cord_train: {key} skipped, its labels have an unexpected shape")
            continue
        buffer = io.BytesIO()
        Image.open(io.BytesIO(row["image"]["bytes"])).convert("RGB").save(
            buffer, format="JPEG", quality=95
        )  # as make_bench_real stores CORD images
        docs.append({"key": key, "group": key, "data": buffer.getvalue(),
                     "fields": gold["fields"], "settings": CORD_SETTINGS})  # fmt: skip
    return docs


def fatura_train_docs() -> list[dict]:
    real.FATURA_IMAGES["train"] = FATURA_PER_TEMPLATE
    return [
        {"key": key, "group": group, "data": data, "fields": gold["fields"]}
        for key, data, _, gold, group, _ in real.fatura_documents("train")
    ]


HOSTILE = "hostile"  # bench-v1's tampered text layers: the cross-check's job, not calibration's


def bench_v1_rows() -> list:
    """bench-v1 dev: each file's every result, matched to its gold document by page range. A
    result matching none (a wrong split) or a look-alike (no gold fields) gives no rows."""
    manifest = ROOT / "eval" / "manifests" / "bench-v1-dev.jsonl"
    entries = [json.loads(line) for line in manifest.read_text().splitlines()]
    entries = [e for e in entries if e["group"] != HOSTILE]
    docs = [{"key": e["id"], "data": (ROOT / e["path"]).read_bytes()} for e in entries]
    cached = outputs("bench_v1_dev", docs)
    rows = []
    for entry in entries:
        golds = json.loads((ROOT / entry["gold"]).read_text())["documents"]
        by_pages = {tuple(g["pages"]): g for g in golds}
        for result in cached.get(entry["id"], []):
            source = result["out"]["source"]
            gold = by_pages.get((source.get("page_from") or 1, source.get("page_to") or 1))
            if gold is None or gold["fields"] is None:
                continue
            rows += rows_from_result(result, gold["fields"], entry["id"], "bench_v1_dev")
    return rows


def source_rows(source: str, docs: list[dict]) -> list:
    cached = outputs(source, docs)
    rows = []
    for doc in docs:
        for result in cached.get(doc["key"], [])[:1]:  # one document per file
            rows += rows_from_result(result, doc["fields"], doc["group"], source)
    return rows


def ece(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        sel = (p >= lo) & ((p < hi) if hi < 1 else (p <= hi))
        if sel.any():
            total += sel.mean() * abs(p[sel].mean() - y[sel].mean())
    return float(total)


def auroc(p: np.ndarray, y: np.ndarray) -> float | None:
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    greater = (pos[:, None] > neg[None, :]).mean() + 0.5 * (pos[:, None] == neg[None, :]).mean()
    return float(greater)


def reliability(p: np.ndarray, y: np.ndarray) -> list[dict]:
    out = []
    for lo in np.arange(0, 1, 0.1):
        sel = (p >= lo) & (p < lo + 0.1 if lo < 0.9 else p <= 1.0)
        if sel.any():
            out.append(
                {
                    "bin": f"{lo:.1f}-{lo + 0.1:.1f}",
                    "fields": int(sel.sum()),
                    "mean_confidence": round(float(p[sel].mean()), 3),
                    "actually_right": round(float(y[sel].mean()), 3),
                }
            )
    return out


def risk_coverage(p: np.ndarray, y: np.ndarray) -> list[dict]:
    out = []
    for t in (0.5, 0.8, 0.9, 0.95, 0.98, 0.99):
        kept = p >= t
        out.append(
            {
                "threshold": t,
                "coverage": round(float(kept.mean()), 3),
                "wrong_among_kept": int(((y == 0) & kept).sum()),
                "error_rate_kept": round(float(1 - y[kept].mean()), 4) if kept.any() else None,
            }
        )
    return out


ERROR_TARGET = 0.005  # Stage 4.2: at most 0.5% of the fields kept may be wrong (your decision)


def choose_threshold(p: np.ndarray, y: np.ndarray, groups, target: float = ERROR_TARGET) -> dict:
    """The lowest confidence threshold whose kept fields (confidence >= threshold) are wrong at
    most `target` of the time, on cross-validated predictions: the most fields kept for the error
    allowed. Fields below it get `low_field_confidence` (review)."""
    best = None
    for t in sorted(set(np.round(p, 4))):
        kept = p >= t
        if not kept.any():
            break
        error = float(1 - y[kept].mean())
        if error <= target:
            best = float(t)
            break
    if best is None:
        return {"target": target, "threshold": None}
    kept = p >= best
    return {
        "target": target,
        "threshold": round(best, 4),
        "coverage": round(float(kept.mean()), 4),
        "kept": int(kept.sum()),
        "wrong_among_kept": int(((y == 0) & kept).sum()),
        "error_rate_kept": round(float(1 - y[kept].mean()), 4),
        "error_rate_kept_ci95": bootstrap_groups(
            groups, lambda s: float(1 - y[s][p[s] >= best].mean()) if (p[s] >= best).any() else None
        ),
        "wrong_sent_to_review": int(((y == 0) & ~kept).sum()),
        "right_sent_to_review": int(((y == 1) & ~kept).sum()),
    }


def by_type(p: np.ndarray, y: np.ndarray, kinds: list[str], groups: list[str]) -> dict:
    overall = choose_threshold(p, y, groups)["threshold"]
    out = {}
    for kind in sorted(set(kinds)):
        mask = np.array([k == kind for k in kinds])
        kept = mask & (p >= overall) if overall is not None else mask
        own = choose_threshold(
            p[mask], y[mask], [g for g, m in zip(groups, mask, strict=True) if m]
        )
        out[kind] = {
            "fields": int(mask.sum()),
            "wrong": int((y[mask] == 0).sum()),
            "auroc": auroc(p[mask], y[mask]),
            "ece": round(ece(p[mask], y[mask]), 4),
            "kept_at_overall": int(kept.sum()),
            "wrong_kept_at_overall": int(((y == 0) & kept).sum()),
            "error_rate_kept_at_overall": round(float(1 - y[kept].mean()), 4)
            if kept.any()
            else None,
            "own_threshold": own.get("threshold"),
        }
    return out


SETTING = ExtractionSettings().min_field_confidence


def at_threshold(p: np.ndarray, y: np.ndarray, kinds: list[str], threshold: float) -> dict:
    def stats(mask: np.ndarray) -> dict:
        kept = mask & (p >= threshold)
        return {
            "fields": int(mask.sum()),
            "kept": int(kept.sum()),
            "wrong_kept": int(((y == 0) & kept).sum()),
            "error_rate_kept": round(float(1 - y[kept].mean()), 4) if kept.any() else None,
        }

    by_kind = {k: stats(np.array([x == k for x in kinds])) for k in sorted(set(kinds))}
    return {"threshold": threshold, "all": stats(np.ones(len(y), bool)), "by_type": by_kind}


def upper_bound(wrong: int, kept: int, confidence: float = 0.95) -> float:
    """The exact (Clopper-Pearson) one-sided upper bound on the error rate: the largest rate
    under which seeing at most `wrong` errors in `kept` fields still has probability
    1 - confidence. With none wrong it is about 3 / kept (the rule of three)."""
    from math import comb

    def at_most(rate: float) -> float:
        return sum(comb(kept, k) * rate**k * (1 - rate) ** (kept - k) for k in range(wrong + 1))

    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if at_most(mid) > 1 - confidence:
            lo = mid
        else:
            hi = mid
    return hi


def proven_thresholds(p: np.ndarray, y: np.ndarray, domains: list[str], groups) -> dict:
    """Per domain: the lowest threshold whose kept fields' error is proven at most ERROR_TARGET
    (95% upper bound), on the cross-validated predictions. None when no threshold proves it."""
    out = {}
    for domain in DOMAINS:
        mask = np.array([d == domain for d in domains])
        result = {"fields": int(mask.sum()), "wrong": int((y[mask] == 0).sum()), "threshold": None}
        for t in sorted(set(np.round(p[mask], 4))):
            kept = mask & (p >= t)
            n, wrong = int(kept.sum()), int(((y == 0) & kept).sum())
            bound = upper_bound(wrong, n) if n else 1.0
            if bound <= ERROR_TARGET:
                result |= {"threshold": float(t), "kept": n, "wrong_kept": wrong,
                           "upper_bound_95": round(bound, 5)}  # fmt: skip
                break
        if result["threshold"] is None and mask.any():
            # How far from proof: the best this domain can show, at its highest scores.
            order = np.argsort(-p[mask])
            ys = y[mask][order]
            best = min((upper_bound(int((ys[:n] == 0).sum()), n), n) for n in range(1, len(ys) + 1))
            result |= {"best_upper_bound_95": round(best[0], 4), "at_kept": best[1]}
        out[domain] = result
    return out


def bootstrap_groups(groups, statistic, resamples=1000, seed=20261022):
    unique = sorted(set(groups))
    index = defaultdict(list)
    for k, g in enumerate(groups):
        index[g].append(k)
    rng = random.Random(seed)
    values = []
    for _ in range(resamples):
        picks = [k for _ in unique for k in index[rng.choice(unique)]]
        v = statistic(np.array(picks))
        if v is not None:
            values.append(v)
    values.sort()
    return [
        round(values[int(0.025 * (len(values) - 1))], 4),
        round(values[int(0.975 * (len(values) - 1))], 4),
    ]


def main() -> None:
    print(f"OCR setup: {setup_name()}", flush=True)
    rows = (
        source_rows("scans", scan_docs())
        + source_rows("photos", photo_docs())
        + source_rows("bench_dev", bench_docs())
        + bench_v1_rows()
        + source_rows("cord_train", cord_train_docs())
        + source_rows("fatura_train", fatura_train_docs())
    )
    feats = [r[0] for r in rows]
    y = np.array([r[1] for r in rows])
    groups = [r[2] for r in rows]
    print(f"{len(rows)} fields with a value, {int((y == 0).sum())} wrong", flush=True)

    # Grouped 5-fold cross-validation.
    unique = sorted(set(groups))
    random.Random(7).shuffle(unique)
    fold_of = {g: k % 5 for k, g in enumerate(unique)}
    p_log = np.zeros(len(rows))
    p_iso = np.zeros(len(rows))
    for fold in range(5):
        train = [k for k, g in enumerate(groups) if fold_of[g] != fold]
        test = [k for k, g in enumerate(groups) if fold_of[g] == fold]
        names, w = fit_logistic([feats[k] for k in train], y[train])
        model = Calibrator(names, tuple(w), "cv", "cv")
        train_scores = [model.predict(feats[k]) for k in train]
        iso = fit_isotonic(train_scores, y[train])
        for k in test:
            p_log[k] = model.predict(feats[k])
            from documind.calibration.model import apply_isotonic

            p_iso[k] = apply_isotonic(iso, p_log[k])
    rule = np.array(
        [
            1.0
            if f["confirmed_any"] or (f["agreement_min"] >= 1.0 and not f["uncertain_method"])
            else 0.0
            for f in feats
        ]
    )

    def summary(p):
        return {
            "ece": round(ece(p, y), 4),
            "ece_ci95": bootstrap_groups(groups, lambda s: ece(p[s], y[s])),
            "brier": round(float(np.mean((p - y) ** 2)), 4),
            "auroc": auroc(p, y),
            "auroc_ci95": bootstrap_groups(groups, lambda s: auroc(p[s], y[s])),
            "reliability": reliability(p, y),
            "risk_coverage": risk_coverage(p, y),
        }

    domains = proven_thresholds(p_log, y, [r[6] for r in rows], groups)
    report = {
        "ocr_setup": setup_name(),
        "rows": len(rows),
        "wrong": int((y == 0).sum()),
        "by_source": {
            s: {
                "fields": sum(r[3] == s for r in rows),
                "wrong": sum(r[3] == s and r[1] == 0 for r in rows),
            }
            for s in ("scans", "photos", "bench_dev", "bench_v1_dev", "cord_train", "fatura_train")
        },
        "logistic_cv": summary(p_log),
        "threshold": choose_threshold(p_log, y, groups),
        # E32: the same rule per document type, and the chosen threshold's error per type.
        "by_type": by_type(p_log, y, [r[5] or "unknown" for r in rows], groups),
        # Like for like with the old model on bench-v1 dev (ECE 0.020, AUROC 0.834, 1.9% wrong
        # kept at 0.925): the cross-validated predictions on those rows only.
        "bench_v1_dev_only": by_type(p_log, y, [r[3] for r in rows], groups).get("bench_v1_dev"),
        # The threshold in use (ExtractionSettings.min_field_confidence), overall and per type.
        "at_setting": at_threshold(p_log, y, [r[5] or "unknown" for r in rows], SETTING),
        "logistic_plus_isotonic_cv": summary(p_iso),
        # ADR-0062: per domain, the threshold proven to keep at most 0.5% wrong.
        "domains": domains,
        "plain_rule": {
            "coverage": round(float(rule.mean()), 3),
            "wrong_among_kept": int(((y == 0) & (rule == 1)).sum()),
            "error_rate_kept": round(float(1 - y[rule == 1].mean()), 4),
        },
    }
    # Final fit on all rows.
    thresholds = {d: v["threshold"] for d, v in domains.items()}
    names, w = fit_logistic(feats, y)
    digest = hashlib.sha256(
        json.dumps([sorted(f.items()) for f in feats] + [y.tolist()]).encode()
    ).hexdigest()
    calibrator = Calibrator(
        names,
        tuple(round(float(v), 6) for v in w),
        f"field-confidence-{dt.date.today():%Y%m%d}-{setup_name()}",
        f"{len(rows)} fields (E15 invoice scans, E25 photos, bench-v0 dev, bench-v1 dev, CORD "
        f"train, FATURA train; OCR "
        f"{setup_name()}),"
        f" sha256 {digest[:16]}",
        thresholds,
    )
    MODEL_PATH.write_text(calibrator.to_json() + "\n", encoding="utf-8")
    report["model"] = {"path": str(MODEL_PATH.relative_to(ROOT)), "version": calibrator.version}
    report["weights"] = dict(
        sorted(zip(names, (round(float(v), 3) for v in w), strict=True), key=lambda kv: -abs(kv[1]))
    )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k not in ("weights",)}, indent=1))


if __name__ == "__main__":
    main()
