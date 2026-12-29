"""Measure how sharp photos are, without OCR, next to how well their numbers were read, to learn
when a photo is too blurry to read (docs/SHARPNESS_DESIGN.md).

    python scripts/sharpness_study.py    # -> var/calibration/sharpness_study.json

For each photo, on the image the OCR reads (the paper outlined and flattened, as in
`pipeline.photo.read_photo`; a scan as it is):
- `relative`: today's measure, Laplacian variance / contrast^2 (`ImageQuality`);
- `scaled`: the same after resizing the image so its text is SCALED_TEXT_PX high. Blur matters
  relative to the size of the characters; at a fixed text height, photos of large and small
  print become comparable;
- the text height.
Photos: the 200 CORD train photos of the readability study (with each photo's share of numbers
read right), and, for reference only, bench-wild dev, CORD dev and the bench-v1 dev photos and
scans. One progress line per photo.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "var" / "calibration" / "sharpness_study.json"
SCALED_TEXT_PX = 20.0


def measure(gray) -> dict:
    import cv2

    from documind.imaging.document import find_document, rectify
    from documind.imaging.quality import measure_quality
    from documind.pipeline.photo import looks_scanned

    flat = gray if looks_scanned(gray) else rectify(gray, find_document(gray)).image
    q = measure_quality(flat)
    out = {"relative": q.relative_sharpness, "text_height_px": q.text_height_px, "scaled": None}
    if q.text_height_px:
        f = SCALED_TEXT_PX / q.text_height_px
        resized = cv2.resize(flat, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        out["scaled"] = measure_quality(resized).relative_sharpness
    return out


def main() -> int:
    import importlib.util

    from documind.ingestion.images import decode_image

    spec = importlib.util.spec_from_file_location("rs", ROOT / "scripts" / "readability_study.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_readability import same_value

    accuracy = {}
    for line in (
        (ROOT / "var/calibration/readability_cord_train.jsonl").read_text("utf-8").split("\n")
    ):
        if line:
            r = json.loads(line)
            labelled = [same_value(w["text"], w["gold"]) for w in r["words"] if w["gold"]]
            accuracy[r["id"]] = sum(labelled) / len(labelled) if len(labelled) >= 3 else None
    items = [("cord-train", key, data) for key, data, _ in rs.photos(200)]
    for manifest, group in (("bench-wild-dev", "wild-dev"), ("bench-real-dev", "real-dev"),
                            ("bench-v1-dev", "v1-dev")):  # fmt: skip
        for x in (ROOT / "eval/manifests" / f"{manifest}.jsonl").read_text("utf-8").split("\n"):
            if x and not (e := json.loads(x))["path"].endswith(".pdf"):
                items.append((group, e["id"], (ROOT / e["path"]).read_bytes()))
    rows, started = [], time.perf_counter()
    for k, (group, key, data) in enumerate(items, 1):
        row = {"group": group, "id": key, **measure(decode_image(data))}
        row["right_share"] = accuracy.get(key)
        rows.append(row)
        left = (time.perf_counter() - started) / k * (len(items) - k) / 60
        print(f"{dt.datetime.now():%H:%M:%S} [{k}/{len(items)}] {key} | about {left:.0f} min left",
              flush=True)  # fmt: skip
    OUT.write_text(json.dumps(rows, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
