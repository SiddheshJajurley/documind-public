"""E31: credit notes and delivery notes as types of their own (Stage 6.2, ADR-0039).

    python experiments/E31-notes/run.py

Files, through the full default pipeline (text-layer check, OCR for scans, LLM off), DMY dates:
- credit notes (`synth.notes`): 40, ten per way of printing the credit (plain, "-1,234.56",
  "(1,234.56)", "CR" after the total);
- delivery notes: 40, about two thirds with a printed total quantity;
- bare look-alikes (`synth.other_documents.RETYPED_KINDS`): an invoice retitled "CREDIT NOTE" or
  "DELIVERY NOTE", 6 each: they lack what the type requires and must go to review;
- batches: invoice + credit note + delivery note in one PDF, 6 (split by Stage 6.1);
- scanned (image-only) versions: 8 credit notes, 8 delivery notes.
Measured: routing, field accuracy against the generator's truth, delivery quantities row by row,
and the safety number: **a document accepted with a wrong field or a wrong quantity**.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from PIL import Image

from documind.extraction.extract import ExtractionSettings
from documind.pdf.text_layer import read_pdf_page
from documind.pipeline.process import LazyEngine, process_all
from documind.sandbox import Sandbox
from documind.synth.invoice import make_invoice
from documind.synth.multipage import _merge
from documind.synth.notes import make_credit_note, make_delivery_note
from documind.synth.other_documents import make_other

OUT = Path(__file__).resolve().parent / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def invoice_gold(seed: int) -> dict:
    inv = make_invoice(seed)
    kv = inv.key_values
    day, month, year = kv["invoice_date"].split("/")
    return {
        "kind": "invoice",
        "supplier_name": kv["supplier"],
        "document_number": kv["invoice_number"],
        "date": f"{year}-{month}-{day}",
        "subtotal": kv["subtotal"].replace(",", ""),
        "tax": kv["tax"].replace(",", ""),
        "total": kv["total"].replace(",", ""),
    }


def scan(pdf: bytes) -> bytes:
    gray, _ = read_pdf_page(pdf, 0, 200)
    buffer = io.BytesIO()
    Image.fromarray(gray).save(buffer, format="PDF", resolution=200)
    return buffer.getvalue()


def files() -> list[tuple[str, bytes, list[dict]]]:
    """(group, pdf, gold per document: kind, fields, quantities)."""

    def gold(note) -> dict:
        return {"kind": note.kind, **note.gold, "quantities": list(note.quantities)}

    out = []
    for k in range(40):
        note = make_credit_note(31_000 + k)
        out.append((f"credit_{note.style}", note.pdf, [gold(note)]))
    for k in range(40):
        note = make_delivery_note(31_100 + k)
        out.append((f"delivery_{note.style}", note.pdf, [gold(note)]))
    for k in range(6):
        out.append(
            ("bare_credit", make_other(31_200 + k, "credit_note"), [{"kind": "credit_note"}])
        )
        out.append(
            ("bare_delivery", make_other(31_300 + k, "delivery_note"), [{"kind": "delivery_note"}])
        )
    for k in range(6):
        c, d = make_credit_note(31_400 + k), make_delivery_note(31_500 + k)
        pdf = _merge([make_invoice(31_600 + k).pdf, c.pdf, d.pdf])
        out.append(("batch", pdf, [invoice_gold(31_600 + k), gold(c), gold(d)]))
    for k in range(8):
        c = make_credit_note(31_700 + k)
        out.append(("scan_credit", scan(c.pdf), [gold(c)]))
        d = make_delivery_note(31_800 + k)
        out.append(("scan_delivery", scan(d.pdf), [gold(d)]))
    return out


def score(result, gold: dict) -> dict:
    x = result.extraction
    accepted = x.decision.action == "accept"
    got = {n: None if f.value is None else str(f.value) for n, f in x.fields.items()}
    truth = {k: v for k, v in gold.items() if k not in ("kind", "quantities")}
    wrong = [n for n, v in truth.items() if got.get(n) is not None and got[n] != v]
    missed = [n for n, v in truth.items() if got.get(n) is None]
    quantities_wrong = False
    if gold["kind"] == "delivery_note" and "quantities" in gold:
        read = [None if i.quantity is None else int(Decimal(i.quantity)) for i in x.line_items]
        quantities_wrong = read != gold["quantities"]
    return {
        "routed": x.document_type.kind,
        "routed_right": x.document_type.kind == gold["kind"],
        "right": len(truth) - len(wrong) - len(missed),
        "wrong": wrong,
        "missed": missed,
        "quantities_wrong": quantities_wrong,
        "accepted": accepted,
        "accepted_wrong": accepted
        and (bool(wrong) or quantities_wrong or x.document_type.kind != gold["kind"]),
        "items": x.line_items_status,
        "reasons": list(x.decision.reasons),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    engine, sandbox = LazyEngine(), Sandbox()
    rows = []
    try:
        for group, pdf, golds in files():
            started = time.perf_counter()
            results = process_all(pdf, SETTINGS, engine, sandbox=sandbox)
            seconds = time.perf_counter() - started
            split_right = len(results) == len(golds)
            docs = [score(r, g) for r, g in zip(results, golds, strict=False)]
            rows.append(
                {
                    "group": group,
                    "split_right": split_right,
                    "documents": docs,
                    "seconds": round(seconds, 1),
                }
            )
            print(group, [(d["routed"], d["accepted"], d["wrong"]) for d in docs], flush=True)
    finally:
        engine.close()
        sandbox.close()
    summary: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        s = summary[r["group"]]
        s["files"] += 1
        s["split_right"] += r["split_right"]
        for d in r["documents"]:
            s["documents"] += 1
            s["routed_right"] += d["routed_right"]
            s["fields_right"] += d["right"]
            s["fields_wrong"] += len(d["wrong"])
            s["fields_missed"] += len(d["missed"])
            s["quantities_wrong"] += d["quantities_wrong"]
            s["accepted"] += d["accepted"]
            s["ACCEPTED_WRONG"] += d["accepted_wrong"]
            s["items_verified"] += d["items"] == "verified"
    total: Counter = Counter()
    for s in summary.values():
        total.update(s)
    reasons = Counter(
        reason.split(":")[0] if ":" not in reason else reason
        for r in rows
        for d in r["documents"]
        if not d["accepted"]
        for reason in d["reasons"]
    )
    report = {
        "summary": {g: dict(s) for g, s in summary.items()} | {"ALL": dict(total)},
        "review_reasons": dict(reasons.most_common()),
        "rows": rows,
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for g, s in report["summary"].items():
        print(g, dict(s))
    print(dict(reasons.most_common(12)))


if __name__ == "__main__":
    main()
