"""E30: every page, and splitting multi-document PDFs (Stage 6.1, docs/PHASE6_DESIGN.md).

    python experiments/E30-multipage/run.py

Files (`synth.multipage`), through the full default pipeline (text-layer check, OCR for scans):
- long invoices with page markers and repeated headers: 6 of 2 pages, 4 of 3 pages;
- long invoices without markers or repeated headers (continuation pages carry only items):
  5 of 2 pages, 3 of 3 pages;
- batches of 2-4 separate documents (invoices, receipts, 2-page invoices): 10;
- scanned (image-only) versions: 4 long with markers, 4 long without, 5 batches.
Measured: does the split match the gold page ranges exactly; field accuracy per document; and the
safety number: **a document accepted with a wrong field**, including a "document" that is really
two documents merged or half of one.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import time
from collections import Counter, defaultdict
from pathlib import Path

from documind.evaluation.fields import score_field
from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import LazyEngine, process_all
from documind.sandbox import Sandbox
from documind.synth.multipage import as_scan, make_batch, make_long_invoice

OUT = Path(__file__).resolve().parent / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
FIELDS = ("supplier_name", "document_number", "date", "due_date", "subtotal", "tax", "total")


def files() -> list[tuple[str, object]]:
    out = []
    out += [("long_markers", make_long_invoice(9200 + k, 2, True)) for k in range(6)]
    out += [("long_markers", make_long_invoice(9210 + k, 3, True)) for k in range(4)]
    out += [("long_bare", make_long_invoice(9220 + k, 2, False)) for k in range(5)]
    out += [("long_bare", make_long_invoice(9230 + k, 3, False)) for k in range(3)]
    rng = random.Random(30)
    for k in range(10):
        parts = [
            (rng.choice(("invoice", "receipt", "long")), 9300 + 10 * k + j)
            for j in range(rng.randint(2, 4))
        ]
        out.append(("batch", make_batch(parts)))
    out += [
        ("scan_long_markers", as_scan(make_long_invoice(9400 + k, 2, True), k)) for k in range(4)
    ]
    out += [("scan_long_bare", as_scan(make_long_invoice(9410 + k, 2, False), k)) for k in range(4)]
    for k in range(5):
        parts = [
            (rng.choice(("invoice", "receipt")), 9500 + 10 * k + j)
            for j in range(rng.randint(2, 3))
        ]
        out.append(("scan_batch", as_scan(make_batch(parts), k)))
    return out


def main() -> None:
    engine, sandbox = LazyEngine(), Sandbox()
    rows = []
    try:
        for group, doc in files():
            started = time.perf_counter()
            results = process_all(doc.pdf, SETTINGS, engine, sandbox=sandbox)
            seconds = time.perf_counter() - started
            gold_ranges = [tuple(g["pages"]) for g in doc.gold]
            got_ranges = [(r.page_from, r.page_to) for r in results]
            by_range = {tuple(g["pages"]): g["fields"] for g in doc.gold}
            docs = []
            for r in results:
                gold = by_range.get((r.page_from, r.page_to))
                fields = r.extraction.fields
                accepted = r.extraction.decision.action == "accept"
                if gold is None:  # a wrong split: this "document" matches no real one
                    docs.append(
                        {"matched": False, "accepted": accepted, "accepted_wrong": accepted}
                    )
                    continue
                outcomes = [
                    score_field(
                        n, None if fields[n].value is None else str(fields[n].value), gold.get(n)
                    )
                    for n in FIELDS
                    if n in gold
                ]
                wrong = [o.field for o in outcomes if o.wrong or (o.fp and not o.tp)]
                docs.append(
                    {
                        "matched": True,
                        "right": sum(o.tp for o in outcomes),
                        "wrong": wrong,
                        "missed": sum(o.fn and not o.fp for o in outcomes),
                        "accepted": accepted,
                        "accepted_wrong": accepted and bool(wrong),
                        "reasons": list(r.extraction.decision.reasons),
                        "items": r.extraction.line_items_status,
                    }
                )
            rows.append(
                {
                    "group": group,
                    "pages": results[0].pages,
                    "gold": gold_ranges,
                    "got": got_ranges,
                    "split_exact": gold_ranges == got_ranges,
                    "documents": docs,
                    "seconds": round(seconds, 1),
                }
            )
            print(
                group,
                gold_ranges,
                got_ranges,
                [d.get("accepted") for d in docs],
                f"{seconds:.0f}s",
                flush=True,
            )
    finally:
        engine.close()
        sandbox.close()
    summary = defaultdict(Counter)
    for r in rows:
        s = summary[r["group"]]
        s["files"] += 1
        s["split_exact"] += r["split_exact"]
        for d in r["documents"]:
            s["documents"] += 1
            s["accepted"] += d["accepted"]
            s["ACCEPTED_WRONG"] += d["accepted_wrong"]
            s["unmatched_results"] += not d["matched"]
            s["fields_right"] += d.get("right", 0)
            s["fields_wrong"] += len(d.get("wrong", []))
            s["fields_missed"] += d.get("missed", 0)
            s["items_verified"] += d.get("items") == "verified"
    total = Counter()
    for s in summary.values():
        total.update(s)
    report = {
        "by_group": {k: dict(v) for k, v in summary.items()},
        "all": dict(total),
        "rows": rows,
    }
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1))
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
