"""Run DocuMind once over a manifest and keep each file's full output, so later analysis does not
redo the OCR (a phone photo takes about 40 s).

    python scripts/ocr_cache.py --manifest eval/manifests/bench-wild-dev.jsonl \
        --out var/bench-wild/ocr-dev.json --date-order MDY

The output file is saved after every file, so an interrupted run resumes, and a file whose OCR
failed is retried on the next run. One progress line per file (time, k/N, seconds, time left).
Outputs of local-evaluation-only data (WildReceipt) must stay under var/, never committed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--date-order", choices=("DMY", "MDY"), default=None)
    args = parser.parse_args()

    from documind.extraction.extract import ExtractionSettings
    from documind.pipeline.process import LazyEngine, process_all

    entries = [
        json.loads(x) for x in args.manifest.read_text(encoding="utf-8").splitlines() if x.strip()
    ]
    done = (
        {d["id"]: d for d in json.loads(args.out.read_text(encoding="utf-8"))}
        if args.out.exists()
        else {}
    )
    todo = [e for e in entries if e["id"] not in done]
    engine = LazyEngine()
    started = time.perf_counter()
    try:
        for k, entry in enumerate(todo, 1):
            options = {"date_order": args.date_order, **entry.get("settings", {})}
            settings = ExtractionSettings(today=dt.date(2026, 12, 31), **options)
            t0 = time.perf_counter()
            try:
                results = process_all((ROOT / entry["path"]).read_bytes(), settings, engine)
            except Exception as e:  # noqa: BLE001 - retried on the next run
                print(f"{dt.datetime.now():%H:%M:%S} skipped {entry['id']}: {e}", flush=True)
                continue
            done[entry["id"]] = {
                "id": entry["id"],
                "settings": entry.get("settings", {}),
                "outputs": [r.to_dict(entry["path"]) for r in results],
            }
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(
                json.dumps(list(done.values()), ensure_ascii=False), encoding="utf-8"
            )
            elapsed = time.perf_counter() - started
            print(
                f"{dt.datetime.now():%H:%M:%S} [{k}/{len(todo)}] {entry['id']}"
                f" {time.perf_counter() - t0:.0f}s | about"
                f" {elapsed / k * (len(todo) - k) / 60:.0f} min left",
                flush=True,
            )
    finally:
        engine.close()
    missing = [e["id"] for e in entries if e["id"] not in done]
    print(f"{len(done)} cached; {len(missing)} missing (run again to retry)")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
