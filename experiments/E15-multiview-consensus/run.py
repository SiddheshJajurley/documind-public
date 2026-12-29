"""E15: does multi-view consensus beat one Tesseract pass on degraded invoices, and at what cost?

    python experiments/E15-multiview-consensus/run.py            # OCR + analysis
    python experiments/E15-multiview-consensus/run.py --reuse    # analysis only, from cached OCR

Every view of every page is OCR'd once and cached in output/ocr.json; each strategy (a subset
of views) is then scored from the cache, so strategies are compared on identical OCR output.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

from documind.domain.geometry import BBox
from documind.evaluation.ocr_metrics import LabeledBox, WordScore, score_words, values_read_exactly
from documind.imaging.quality import measure_quality
from documind.imaging.views import (
    BASE,
    CONTRAST_BINARY,
    DENOISED,
    SPARSE,
    UPSCALED,
    UPSCALED_SHARP,
    UPSCALED_SPARSE,
    render_view,
)
from documind.ocr.base import OcrWord
from documind.ocr.consensus import ViewReading, build_consensus
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import extract_words, render_gray
from documind.synth.degrade import Degradation, degrade
from documind.synth.invoice import make_invoice

SEEDS = range(100, 110)  # not used by any test
DPI = 200
CONDITIONS = (
    Degradation("clean"),
    Degradation("blur_1.2", blur_sigma=1.2),
    Degradation("blur_2.0", blur_sigma=2.0),
    Degradation("lowres_100dpi", scale=0.5),
    Degradation("noise_jpeg", noise_sigma=20.0, jpeg_quality=35),
    Degradation("phone_like", blur_sigma=1.5, scale=0.6, noise_sigma=10.0, jpeg_quality=50),
)
# The view set and adaptive rules are frozen as they were when this experiment's OCR ran
# (2026-10-21), so `--reuse` re-scores exactly the cached readings. The library's own
# plan_views has since changed (2-4x enlargement, a flattening view); see E16.
VIEWS = {
    v.name: v
    for v in (BASE, SPARSE, UPSCALED, UPSCALED_SHARP, UPSCALED_SPARSE, CONTRAST_BINARY, DENOISED)
}
STRATEGIES = {
    "base_only": ["base"],
    "base+sparse": ["base", "sparse"],
    "adaptive": None,  # _adaptive_as_run() decides per page from measured quality
    "all_views": list(VIEWS),
}
OUT = Path(__file__).parent / "output"


def _adaptive_as_run(page: dict) -> list[str]:
    """plan_views() as it was when the OCR ran. Note the contrast rule: plain gray-level
    standard deviation, which turned out to flag every clean page (see README)."""
    q = page["quality"]
    names = ["base", "sparse"]
    if (q.text_height_px is not None and q.text_height_px < 18) or q.sharpness < 1500:
        names += ["up2_sharp", "up2_sparse"]
    if q.noise_sigma > 6:
        names.append("denoise")
    if float(page["gray"].std()) < 40:
        names.append("clahe_bin")
    return names


def build_pages() -> dict[str, list[dict]]:
    pages: dict[str, list[dict]] = {}
    for condition in CONDITIONS:
        pages[condition.name] = []
        for seed in SEEDS:
            invoice = make_invoice(seed)
            page = pdfium.PdfDocument(invoice.pdf)[0]
            gray = degrade(render_gray(page, DPI), condition, seed=seed)
            h, w = gray.shape
            truth = [LabeledBox(t.text, t.box.scaled(w, h)) for t in extract_words(page)]
            pages[condition.name].append(
                {
                    "seed": seed,
                    "gray": gray,
                    "truth": truth,
                    "keys": invoice.key_values,
                    "dpi": round(DPI * condition.scale),
                    "quality": measure_quality(gray),
                }
            )
    return pages


def run_ocr(pages: dict[str, list[dict]], engine: TesseractEngine) -> dict:
    cache: dict = {"seconds": {}, "words": {}}
    start = time.perf_counter()
    engine.version()
    cache["container_overhead_s"] = round(time.perf_counter() - start, 2)
    for condition, plist in pages.items():
        for name, spec in VIEWS.items():
            views = [render_view(p["gray"], spec) for p in plist]
            start = time.perf_counter()
            batch = engine.recognize_batch(
                [v.image for v in views],
                psm=spec.psm,
                dpi=[round(p["dpi"] * spec.upscale) for p in plist],
            )
            cache["seconds"][f"{condition}|{name}"] = time.perf_counter() - start
            for p, v, words in zip(plist, views, batch, strict=True):
                cache["words"][f"{condition}|{name}|{p['seed']}"] = [
                    [w.text, w.confidence, *_box(v.to_canonical.map_box(w.box)[1]), w.line_id]
                    for w in words
                ]
            print(f"  {condition:14s} {name:11s} {cache['seconds'][f'{condition}|{name}']:6.1f} s")
    return cache


def _box(b: BBox) -> list[float]:
    return [b.x0, b.y0, b.x1, b.y1]


def words_of(cache: dict, condition: str, view: str, seed: int) -> list[OcrWord]:
    return [
        OcrWord(t, c, BBox(x0, y0, x1, y1), line)
        for t, c, x0, y0, x1, y1, line in cache["words"][f"{condition}|{view}|{seed}"]
    ]


def paired_bootstrap(a: list[WordScore], b: list[WordScore], n: int = 4000) -> tuple[float, float]:
    """95% interval of (accuracy of b) - (accuracy of a), resampling pages (proposal I.4)."""
    rng = random.Random(0)
    diffs = []
    for _ in range(n):
        idx = [rng.randrange(len(a)) for _ in a]
        sa, sb = sum((a[i] for i in idx), WordScore()), sum((b[i] for i in idx), WordScore())
        diffs.append(sb.word_accuracy - sa.word_accuracy)
    diffs.sort()
    return diffs[int(0.025 * n)], diffs[int(0.975 * n)]


def analyze(pages: dict[str, list[dict]], cache: dict) -> dict:
    report: dict = {"container_overhead_s": cache["container_overhead_s"], "conditions": {}}
    n_pages = len(SEEDS)
    for condition, plist in pages.items():
        seconds_per_page = {v: cache["seconds"][f"{condition}|{v}"] / n_pages for v in VIEWS}
        rows, per_page_scores = {}, {}
        # Each view alone, without consensus.
        for v in VIEWS:
            scores = [
                score_words(p["truth"], _labeled(words_of(cache, condition, v, p["seed"])))
                for p in plist
            ]
            rows[f"view:{v}"] = _row(
                scores,
                plist,
                [words_of(cache, condition, v, p["seed"]) for p in plist],
                seconds_per_page[v] * n_pages,
            )
        # Consensus strategies.
        method_hits: dict[str, Counter] = defaultdict(Counter)
        agreement_hits: dict[str, Counter] = defaultdict(Counter)
        for strategy, chosen in STRATEGIES.items():
            scores, predictions, cost = [], [], 0.0
            for p in plist:
                names = chosen or _adaptive_as_run(p)
                readings = [
                    ViewReading(n, tuple(words_of(cache, condition, n, p["seed"])), VIEWS[n].weight)
                    for n in names
                ]
                consensus = build_consensus(readings)
                predicted = [LabeledBox(w.text, w.box) for w in consensus.words]
                scores.append(score_words(p["truth"], predicted))
                predictions.append(predicted)
                cost += sum(seconds_per_page[n] for n in names)
                if strategy == "all_views":
                    _bucket(consensus.words, p["truth"], method_hits, agreement_hits)
            rows[strategy] = _row(scores, plist, predictions, cost)
            per_page_scores[strategy] = scores
        low, high = paired_bootstrap(per_page_scores["base_only"], per_page_scores["all_views"])
        report["conditions"][condition] = {
            "median_text_height_px": float(
                np.median([p["quality"].text_height_px or 0 for p in plist])
            ),
            "median_sharpness": float(np.median([p["quality"].sharpness for p in plist])),
            "median_noise_sigma": float(np.median([p["quality"].noise_sigma for p in plist])),
            "adaptive_views_used": dict(Counter(",".join(_adaptive_as_run(p)) for p in plist)),
            "strategies": rows,
            "all_views_minus_base_word_acc_95ci": [round(low, 4), round(high, 4)],
            "all_views_accuracy_by_method": _rates(method_hits),
            "all_views_accuracy_by_agreement": _rates(agreement_hits),
        }
    return report


def _labeled(words: list[OcrWord]) -> list[LabeledBox]:
    return [LabeledBox(w.text, w.box) for w in words]


def _row(scores: list[WordScore], plist: list[dict], predictions, ocr_seconds: float) -> dict:
    total = sum(scores, WordScore())
    keys = [
        hit
        for p, pred in zip(plist, predictions, strict=True)
        for hit in values_read_exactly(list(p["keys"].values()), _as_labeled(pred)).values()
    ]
    return {
        "word_acc": round(total.word_accuracy, 4),
        "numeric_acc": round(total.numeric_accuracy, 4),
        "cer": round(total.cer, 4),
        "false_pos": total.false_positives,
        "key_values_exact": f"{sum(keys)}/{len(keys)}",
        "ocr_s_per_page": round(ocr_seconds / len(plist), 2),
    }


def _as_labeled(pred) -> list[LabeledBox]:
    return pred if pred and isinstance(pred[0], LabeledBox) else _labeled(pred)


def _bucket(words, truth, method_hits, agreement_hits) -> None:
    """For each consensus word: was it right? Grouped by decision method and by agreement."""
    for w in words:
        cx, cy = w.box.center
        match = max(
            (t for t in truth if t.box.expanded(0.3 * t.box.height).contains_point(cx, cy)),
            key=lambda t: t.box.iou(w.box),
            default=None,
        )
        correct = match is not None and match.text == w.text
        method_hits[w.method]["n"] += 1
        method_hits[w.method]["ok"] += correct
        band = (
            "1.00"
            if w.agreement >= 0.999
            else ">=0.75"
            if w.agreement >= 0.75
            else ">=0.50"
            if w.agreement >= 0.5
            else "<0.50"
        )
        agreement_hits[band]["n"] += 1
        agreement_hits[band]["ok"] += correct


def _rates(hits: dict[str, Counter]) -> dict[str, str]:
    return {k: f"{c['ok']}/{c['n']} = {c['ok'] / c['n']:.3f}" for k, c in sorted(hits.items())}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse", action="store_true", help="reuse cached OCR output")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    print("rendering and degrading pages ...")
    pages = build_pages()
    cache_path = OUT / "ocr.json"
    if args.reuse:
        cache = json.loads(cache_path.read_text())
    else:
        engine = TesseractEngine.autodetect()
        if engine is None:
            raise SystemExit("no Tesseract found (native or the documind/tesseract Docker image)")
        print(f"engine: {engine.version()} ({'docker' if engine.docker_image else 'native'})")
        cache = run_ocr(pages, engine)
        cache_path.write_text(json.dumps(cache))
    report = analyze(pages, cache)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
