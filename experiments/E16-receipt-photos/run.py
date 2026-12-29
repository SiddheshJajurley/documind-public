"""E16: Cases A, B and C, plus camera edge cases. Phone photos of long receipts, end to end.

    python experiments/E16-receipt-photos/run.py [--workers 4]

Each photo goes through the real pipeline:
1. find the receipt and flatten it;
2. fix its orientation;
3. choose views from the measured quality;
4. OCR each view, take the consensus, and recover unread ink;
5. give a readability verdict.

Every receipt is synthetic, so the true text and position of every word are known.

The safety question for each scenario: **was any photo accepted while a key value
(total, subtotal, tax, date) was wrong?** That count must be zero. A retake or a review costs
time; a silently wrong total costs money.

Photos are processed in parallel (default 4 at a time, Tesseract limited to 2 threads each)
through one persistent Tesseract container, because each photo needs about six OCR calls.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from documind.evaluation.ocr_metrics import LabeledBox, WordScore, score_words
from documind.ocr.readability import Action
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.photo import read_photo
from documind.synth.photo import PhotoConditions, photograph
from documind.synth.receipt import make_receipt

SEEDS = range(300, 308)  # not used by any test
RENDER_DPI = 300
SCENARIOS = (
    # Case A, and the distance sweep of case B
    PhotoConditions("A_clear", 1700),
    PhotoConditions("B_far_900px", 900),
    PhotoConditions("B_far_650px", 650),
    PhotoConditions("B_far_450px", 450),
    PhotoConditions("B_long_receipt_far", 1000),  # 34 items: a long receipt, small text
    # Case C
    PhotoConditions("C_blurry", 1650, blur_sigma=2.0),
    PhotoConditions("C_motion_blur", 1650, motion_px=9),
    PhotoConditions("C_faded_shadow", 1650, fade=0.55, shading=0.45),
    PhotoConditions("C_folded", 1650, folds=2, shading=0.2),
    PhotoConditions("C_combined", 1650, blur_sigma=1.5, fade=0.4, shading=0.3, folds=1),
    # Camera and framing edge cases
    PhotoConditions("D_severe_perspective", 1650, perspective=0.30),
    PhotoConditions("D_upside_down", 1650, tilt_deg=180),
    PhotoConditions("D_sideways", 1100, tilt_deg=90),
    PhotoConditions("E_cut_off", 2300),
    PhotoConditions("E_two_receipts", 1500, second_receipt=True),
)
ITEMS = {"B_long_receipt_far": 34}  # every other scenario: the generator's own 12-24 items
KEY_LABELS = {
    "TOTAL": "total",
    "SUBTOTAL": "subtotal",
    "Date:": "date",
    "5%": "tax",
    "9%": "tax",
    "20%": "tax",
}
OUT = Path(__file__).parent / "output"


def key_value_hits(truth: list[LabeledBox], predicted: list[LabeledBox]) -> dict[str, bool]:
    """Was each key value read exactly *at its own position* (the word after its label)?"""
    hits = {}
    for i, word in enumerate(truth[:-1]):
        name = KEY_LABELS.get(word.text)
        if name is None or name in hits:
            continue
        target = truth[i + 1]
        inside = [
            p
            for p in predicted
            if target.box.expanded(0.3 * target.box.height).contains_point(*p.box.center)
        ]
        read = " ".join(p.text for p in sorted(inside, key=lambda p: p.box.x0))
        hits[name] = read == target.text
    return hits


def process_photo(engine: TesseractEngine, scenario: PhotoConditions, seed: int) -> dict:
    rng = random.Random(seed)  # each photo gets its own tilt and perspective
    conditions = _with(
        scenario,
        tilt_deg=scenario.tilt_deg + rng.uniform(-8, 8),
        perspective=scenario.perspective or rng.uniform(0.03, 0.10),
    )
    receipt = make_receipt(seed, n_items=ITEMS.get(scenario.name))
    gray, words = read_pdf_page(receipt.pdf, 0, RENDER_DPI)  # PDFium is not thread-safe
    h, w = gray.shape
    photo = photograph(gray, conditions, seed=seed)

    start = time.perf_counter()
    result = read_photo(photo.image, engine)
    seconds = time.perf_counter() - start

    truth_boxes = photo.boxes_in_frame(
        [t.box.scaled(w, h) for t in words], result.rectified.to_source
    )
    truth = [LabeledBox(t.text, b) for t, b in zip(words, truth_boxes, strict=True)]
    base = [LabeledBox(o.text, o.box) for o in result.page.per_view.get("base", [])]
    fused = [LabeledBox(c.text, c.box) for c in result.page.words]  # includes recovered words
    keys = key_value_hits(truth, fused)
    region = result.rectified.region
    return {
        "scenario": scenario.name,
        "base_score": score_words(truth, base),
        "fused_score": score_words(truth, fused),
        "row": {
            "seed": seed,
            "found": region is not None,
            "corner_error_pct": None
            if region is None
            # Order-independent: a rotated receipt's corner list may start at another corner.
            else round(
                100
                * min(
                    float(np.abs(np.roll(region.corners, k, axis=0) - photo.corners).max())
                    for k in range(4)
                )
                / conditions.receipt_height_px,
                2,
            ),
            "text_height_px": result.page.quality.text_height_px,
            "rotation_applied": result.rectified.rotation,
            "orientation_confidence": result.orientation_confidence,
            "touches_border": bool(region and region.touches_border),
            "competing_regions": region.competing_regions if region else None,
            "recovered_words": len(result.page.recovery.recovered),
            "unreadable_marks": len(result.page.recovery.unreadable),
            "views": [v.name for v in result.page.views],
            "verdict": result.readability.action.value,
            "reasons": list(result.readability.reasons),
            "key_values_right": keys,
            "all_keys_right": all(keys.values()) and len(keys) == 4,
            "seconds": round(seconds, 1),
        },
    }


def summarize(name: str, results: list[dict]) -> dict:
    rows = sorted((r["row"] for r in results), key=lambda r: r["seed"])
    base = sum((r["base_score"] for r in results), WordScore())
    fused = sum((r["fused_score"] for r in results), WordScore())
    accepted = [r for r in rows if r["verdict"] == Action.ACCEPT.value]
    return {
        "median_text_height_px": float(np.median([r["text_height_px"] or 0 for r in rows])),
        "found": sum(r["found"] for r in rows),
        "max_corner_error_pct": max((r["corner_error_pct"] or 0) for r in rows),
        "rotations": dict(Counter(r["rotation_applied"] for r in rows)),
        "word_acc_base": round(base.word_accuracy, 4),
        "word_acc_final": round(fused.word_accuracy, 4),
        "numeric_acc_base": round(base.numeric_accuracy, 4),
        "numeric_acc_final": round(fused.numeric_accuracy, 4),
        "false_pos_base": base.false_positives,
        "false_pos_final": fused.false_positives,
        "key_values_right": f"{sum(sum(r['key_values_right'].values()) for r in rows)}/"
        f"{sum(len(r['key_values_right']) for r in rows)}",
        "verdicts": dict(Counter(r["verdict"] for r in rows)),
        "reasons": dict(Counter(reason for r in rows for reason in r["reasons"])),
        "accepted_and_all_keys_right": sum(r["all_keys_right"] for r in accepted),
        "flagged_and_had_errors": sum(
            not r["all_keys_right"] for r in rows if r["verdict"] != Action.ACCEPT.value
        ),
        "SILENT_ERRORS_accepted_with_a_wrong_key_value": sum(
            not r["all_keys_right"] for r in accepted
        ),
        "mean_seconds_per_photo": round(sum(r["seconds"] for r in rows) / len(rows), 1),
        "photos": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    engine = TesseractEngine.autodetect(persistent=True, threads=2)
    if engine is None:
        raise SystemExit("no Tesseract found (native or the documind/tesseract Docker image)")
    OUT.mkdir(exist_ok=True)
    started = time.perf_counter()
    results: dict[str, list[dict]] = defaultdict(list)
    errors: list[dict] = []
    with engine, ThreadPoolExecutor(args.workers) as pool:
        version = engine.version()
        futures = {
            pool.submit(process_photo, engine, s, seed): (s.name, seed)
            for s in SCENARIOS
            for seed in SEEDS
        }
        for done, future in enumerate(as_completed(futures), start=1):
            try:
                r = future.result()
            except Exception as e:  # noqa: BLE001 - one bad photo must not end a long run
                errors.append({"photo": futures[future], "error": repr(e)})
                print(f"[{done:3d}/{len(futures)}] {futures[future]} FAILED: {e!r}", flush=True)
                continue
            results[r["scenario"]].append(r)
            row = r["row"]
            print(
                f"[{done:3d}/{len(futures)} {time.perf_counter() - started:6.0f}s] "
                f"{r['scenario']:20s} seed {row['seed']}  {row['verdict']:12s} "
                f"keys {sum(row['key_values_right'].values())}/{len(row['key_values_right'])}  "
                f"{row['seconds']:5.1f}s",
                flush=True,
            )
    report = {
        "engine": version,
        "workers": args.workers,
        "wall_seconds": round(time.perf_counter() - started),
        "errors": errors,
        "scenarios": {
            s.name: summarize(s.name, results[s.name]) for s in SCENARIOS if results[s.name]
        },
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(
        "\nscenario              text px  words base->final  numbers base->final  keys    "
        "verdicts                                silent"
    )
    for name, s in report["scenarios"].items():
        print(
            f"{name:20s} {s['median_text_height_px']:7.1f}  {s['word_acc_base']:.3f}->"
            f"{s['word_acc_final']:.3f}        "
            f"{s['numeric_acc_base']:.3f}->{s['numeric_acc_final']:.3f}"
            f"        {s['key_values_right']:6s}  {s['verdicts']!s:40s} "
            f"{s['SILENT_ERRORS_accepted_with_a_wrong_key_value']}"
        )
    print(f"\nwall time {report['wall_seconds']} s with {args.workers} workers")


def _with(c: PhotoConditions, **changes) -> PhotoConditions:
    fields = {f: getattr(c, f) for f in PhotoConditions.__dataclass_fields__}
    return PhotoConditions(**(fields | changes))


if __name__ == "__main__":
    main()
