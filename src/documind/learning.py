"""What reviews teach (ADR-0077): how right the machine is on this installation's own documents,
which review reasons are worth a person's time, and the approved documents as a benchmark.

Approved documents are the only real evidence of accuracy (ADR-0063): the public sets cannot show
it. A value counts as right when the reviewer approved the document without changing it, so a
mistake the reviewer missed counts as right too; the report says so.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import select

from documind.evaluation.fields import FIELD_TYPES, canonical
from documind.review import effective
from documind.storage import db
from documind.storage.blobs import BlobStore
from documind.storage.models import Document, Extraction, ReviewEvent
from documind.suppliers import supplier_key
from documind.verification.items import effective_items

SUFFIX = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}
TEST_SHARE = 0.3
NOTE = "A mistake the reviewer did not notice counts as right."


def _same(name: str, a: str | None, b: str | None) -> bool:
    kind = FIELD_TYPES.get(name, "text")
    return canonical(kind, a) == canonical(kind, b)


def _reason(code: str) -> str:
    """`total:low_field_confidence` as it is; a code with an item or discrepancy id without it,
    so the same problem on different rows is counted together."""
    parts = code.split(":")
    if parts[0] == "approval_check" and len(parts) > 3:
        return ":".join((*parts[:2], parts[-1]))
    return code


def report(database_url: str) -> dict:
    fields: dict[str, Counter] = defaultdict(Counter)
    reasons: dict[str, Counter] = defaultdict(Counter)
    totals = Counter()
    minutes = []
    with db.session_scope(database_url) as session:
        spans: dict = defaultdict(list)
        for extraction_id, at in session.execute(
            select(ReviewEvent.extraction_id, ReviewEvent.created_at)
        ):
            spans[extraction_id].append(at)
        rows = session.execute(
            select(
                Extraction.id,
                Extraction.action,
                Extraction.result["fields"],
                Extraction.result["decision"]["reasons"],
                Extraction.reviewed,
                Extraction.reviewed_items,
            ).where(Extraction.review_status == "approved")
        )
        for extraction_id, action, machine, codes, reviewed, reviewed_items in rows:
            values = effective({"fields": machine}, reviewed or {})
            changed = False
            for name, value in values.items():
                before = machine[name]["value"]
                if before is None and value is None:
                    continue
                outcome = (
                    "right" if _same(name, before, value)
                    else "missed" if before is None
                    else "wrong"
                )  # fmt: skip
                fields[name][outcome] += 1
                changed |= outcome != "right"
            changed |= _items_changed(reviewed_items)
            totals["approved"] += 1
            totals["changed"] += changed
            if action == "accept":
                totals["accepted"] += 1
                totals["accepted_but_changed"] += changed
            for code in {_reason(c) for c in codes or ()}:
                reasons[code]["documents"] += 1
                reasons[code]["changed"] += changed
            at = spans.get(extraction_id, [])
            if len(at) > 1:
                minutes.append((max(at) - min(at)).total_seconds() / 60)
    return {
        "approved": totals["approved"],
        "approved_with_changes": totals["changed"],
        "accepted_automatically": totals["accepted"],
        "accepted_but_a_person_changed_it": totals["accepted_but_changed"],
        "review_minutes_median": round(statistics.median(minutes), 1) if minutes else None,
        "fields": {
            name: {
                "right": c["right"],
                "wrong": c["wrong"],
                "missed": c["missed"],
                "right_share": round(c["right"] / c.total(), 3),
            }
            for name, c in sorted(fields.items(), key=lambda kv: kv[1]["right"] / kv[1].total())
        },
        # A reason whose documents needed no change cost time and found nothing.
        "review_reasons": [
            {"reason": code, "documents": c["documents"], "of_which_changed": c["changed"]}
            for code, c in sorted(reasons.items(), key=lambda kv: (-kv[1]["documents"], kv[0]))
        ],
        "note": NOTE,
    }


def _items_changed(reviewed_items: dict | None) -> bool:
    """A row corrected, removed or added (added rows are `a<n>`, verification/items.py)."""
    return any(
        rid.startswith("a")
        or record.get("removed")
        or any(cell.get("state") == "corrected" for cell in (record.get("reviewed") or {}).values())
        for rid, record in ((reviewed_items or {}).get("rows") or {}).items()
    )


def split_of(group: str) -> str:
    """By supplier, always the same way: a supplier is only ever in one split, so the test split
    measures suppliers nobody tuned on."""
    share = int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "test" if share < TEST_SHARE else "dev"


def export_benchmark(database_url: str, blobs: BlobStore, out: Path) -> dict:
    """Approved documents as a benchmark `eval run` reads: the files, their approved values and
    a manifest per split. A file with several documents counts only when all are approved."""
    out = Path(out)
    for folder in ("files", "gold", "eval/manifests"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    entries: dict[str, list[dict]] = {"dev": [], "test": []}
    incomplete = 0
    with db.session_scope(database_url) as session:
        documents = session.execute(
            select(Document.id, Document.sha256, Document.media_type)
            .where(Document.extractions.any(Extraction.review_status == "approved"))
            .order_by(Document.sha256)
        ).all()
        for document_id, sha256, media_type in documents:
            readings = defaultdict(list)
            for e in session.scalars(
                select(Extraction)
                .where(Extraction.document_id == document_id)
                .order_by(Extraction.created_at, Extraction.part)
            ):
                readings[e.config_sha256].append(e)
            parts = next(
                (
                    p
                    for p in reversed(readings.values())
                    if len(p) == p[0].parts and all(e.review_status == "approved" for e in p)
                ),
                None,
            )
            if parts is None:
                incomplete += 1
                continue
            golds = [_gold(e) for e in parts]
            supplier = supplier_key(golds[0]["fields"].get("supplier_name")) or sha256
            split = split_of(supplier)
            file, gold = f"files/{sha256}{SUFFIX[media_type]}", f"gold/{sha256}.json"
            (out / file).write_bytes(blobs.read(sha256))
            (out / gold).write_text(
                json.dumps({"documents": golds}, indent=1, ensure_ascii=False), encoding="utf-8"
            )
            settings = parts[0].result.get("settings") or {}
            entries[split].append(
                {
                    "id": sha256[:16],
                    "path": file,
                    "sha256": sha256,
                    "split": split,
                    "group": hashlib.sha256(supplier.encode()).hexdigest()[:12],
                    "type": golds[0]["kind"],
                    "gold": gold,
                    "license": "private",
                    "settings": {
                        k: settings[k] for k in ("date_order", "decimal_hint") if settings.get(k)
                    },
                }
            )
    for split, lines in entries.items():
        text = "".join(json.dumps(line) + "\n" for line in lines)
        (out / "eval" / "manifests" / f"{split}.jsonl").write_text(
            text, encoding="utf-8", newline="\n"
        )
    return {
        "dev": len(entries["dev"]),
        "test": len(entries["test"]),
        "suppliers": len({e["group"] for lines in entries.values() for e in lines}),
        "left_out_not_fully_approved": incomplete,
    }


def _gold(e: Extraction) -> dict:
    values = effective(e.result, e.reviewed or {})
    return {
        "pages": [e.page_from or 1, e.page_to or 1],
        "kind": (e.result.get("document_type") or {}).get("kind"),
        "fields": {name: values.get(name) for name in FIELD_TYPES},
        "line_items": [
            {k: r[k] for k in ("description", "quantity", "unit_price", "amount")}
            for r in effective_items(e.result, e.reviewed_items)
            if not r["removed"]
        ],
    }
