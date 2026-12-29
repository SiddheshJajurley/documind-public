"""Controlled blur on CORD **train** photos: blur of known strength, read by the production photo
pipeline, every number checked against its label (docs/SHARPNESS_DESIGN.md; ADR-0060).

    python scripts/blur_study.py    # -> var/calibration/blur_cord_train.jsonl

Photos: the first PHOTOS photos of the ADR-0059 readability study whose numbers were read well
(at least GOOD_SHARE right, at least 3 labelled numbers). Each is read as it is and blurred with
a Gaussian of sigma = k x its character height, for k in STRENGTHS. One JSON line per image,
written as soon as it is read (an interrupted run resumes); one progress line per image.

Measures kept per image, to learn which tracks the collapse of reading:
- `relative`: Laplacian variance / contrast^2 of the read page (`ImageQuality`, today);
- `scaled`: the same after resizing the page so its text is 20 px high;
- `edge_width`: Gaussian width of the text edges, in character heights, from contrast and the
  steepest gradients (a blurred step edge's slope is contrast / (sigma * sqrt(2 pi)));
- `seen`: mean seen agreement of the page's numbers (ADR-0059).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import math
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "var" / "calibration" / "readability_cord_train.jsonl"
OUT = ROOT / "var" / "calibration" / "blur_cord_train.jsonl"
PHOTOS = 40
GOOD_SHARE = 0.9
STRENGTHS = (0.0, 0.03, 0.06, 0.09, 0.12, 0.15)
SCALED_TEXT_PX = 20.0


def edge_width(gray, quality) -> float | None:
    import cv2
    import numpy as np

    if not quality.text_height_px or quality.contrast <= 0:
        return None
    g = gray.astype(np.float64)
    gx = cv2.Sobel(g, cv2.CV_64F, 1, 0, ksize=3) / 8
    gy = cv2.Sobel(g, cv2.CV_64F, 0, 1, ksize=3) / 8
    magnitude = np.hypot(gx, gy)
    strong = magnitude[magnitude > 0.1 * quality.contrast]
    if strong.size < 100:
        return None
    slope = float(np.percentile(strong, 90))
    return quality.contrast / (math.sqrt(2 * math.pi) * slope) / quality.text_height_px


def scaled(gray, quality) -> float | None:
    import cv2

    from documind.imaging.quality import measure_quality

    if not quality.text_height_px:
        return None
    f = SCALED_TEXT_PX / quality.text_height_px
    return measure_quality(
        cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    ).relative_sharpness


def main() -> int:
    import cv2

    from documind.imaging.document import find_document, rectify
    from documind.imaging.quality import measure_quality
    from documind.ingestion.images import decode_image
    from documind.pipeline.photo import looks_scanned, read_photo
    from documind.pipeline.process import LazyEngine

    def load(name: str):
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    rs, br = load("readability_study"), load("build_readability")
    good = []
    for line in STUDY.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        labelled = [br.same_value(w["text"], w["gold"]) for w in r["words"] if w["gold"]]
        if len(labelled) >= 3 and sum(labelled) / len(labelled) >= GOOD_SHARE:
            good.append(r["id"])
    chosen = set(good[:PHOTOS])
    photos = [p for p in rs.photos(200) if p[0] in chosen]

    done = set()
    if OUT.exists():
        done = {json.loads(x)["image"] for x in OUT.read_text(encoding="utf-8").splitlines() if x}
    todo = [(key, data, gt, k) for key, data, gt in photos for k in STRENGTHS]
    todo = [t for t in todo if f"{t[0]}@{t[3]}" not in done]
    engine = LazyEngine()
    started = time.perf_counter()
    try:
        setup = engine()
        for n, (key, data, gt, k) in enumerate(todo, 1):
            t0 = time.perf_counter()
            image = decode_image(data)
            if k:
                # Character height as the pipeline will see it: on the flattened page.
                flat = image if looks_scanned(image) else rectify(image, find_document(image)).image
                height = measure_quality(flat).text_height_px or 20.0
                image = cv2.GaussianBlur(image, (0, 0), k * height)
            try:
                result = read_photo(
                    image, setup.engine, views=setup.views, voters=setup.voters,
                    voter_weight=setup.voter_weight,
                )  # fmt: skip
            except Exception as e:  # noqa: BLE001 - retried on the next run
                print(f"{dt.datetime.now():%H:%M:%S} skipped {key}@{k}: {e}", flush=True)
                continue
            gold = rs.gold_words(gt)
            right = []
            seen = []
            for w in result.page.words:
                if not any(ch.isdigit() for ch in w.text):
                    continue
                seen.append(w.seen_agreement)
                _, box = result.rectified.to_source.map_box(w.box)
                b = (box.x0, box.y0, box.x1, box.y1)
                text, best = max(((t, rs._overlap(b, g)) for t, g in gold), key=lambda x: x[1],
                                 default=("", 0.0))  # fmt: skip
                if best >= 0.5:
                    right.append(br.same_value(w.text, text))
            flat = result.rectified.image
            quality = measure_quality(flat)
            row = {
                "image": f"{key}@{k}", "photo": key, "strength": k,
                "numbers": len(seen), "labelled": len(right),
                "right_share": sum(right) / len(right) if right else None,
                "relative": quality.relative_sharpness, "scaled": scaled(flat, quality),
                "edge_width": edge_width(flat, quality),
                "seen": statistics.mean(seen) if seen else None,
                "text_height_px": quality.text_height_px,
                "action": result.readability.action.value,
                "reasons": list(result.readability.reasons),
            }  # fmt: skip
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            elapsed = time.perf_counter() - started
            print(
                f"{dt.datetime.now():%H:%M:%S} [{n}/{len(todo)}] {key}@{k}"
                f" {time.perf_counter() - t0:.0f}s, {len(right)} labelled numbers,"
                f" {row['right_share'] if right else 0:.2f} right | about"
                f" {elapsed / n * (len(todo) - n) / 60:.0f} min left",
                flush=True,
            )
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
