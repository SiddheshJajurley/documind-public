"""Evaluation harness v0: run a manifest through the real pipeline, score it, write a report.

    python -m documind eval run --manifest eval/manifests/bench-v0-dev.jsonl \\
        --out eval/baselines/bench-v0-dev [--final]

- **Integrity:** every document's sha256 is checked before anything runs. A changed or missing
  file stops the run: the benchmark never changes silently.
- **Frozen test split:** a manifest with test documents is refused without `--final`, and every
  `--final` run is appended to var/eval-runs.log (proposal I.3).
- **Same code as production:** each document goes through `pipeline.process.process_file`.
- **Report:** JSON and Markdown, with the run facts (manifest hash, config hash, versions,
  hardware), per-field P / R / F1 with bootstrap intervals, the safety metrics, line items,
  decisions, a breakdown per reading path, timings, and a per-document error table.

Line items (v0): rows are matched on the amount multiset (on the quantity multiset for delivery
notes, which have no amounts); Hungarian matching on description and amount comes later. Design:
docs/PHASE1_COMPLETION_DESIGN.md, section 3.

**bench-v1** (Stage 6.3, docs/BENCH_V1_DESIGN.md): a gold file lists the documents in the file
(`{"documents": [{"pages", "kind", "fields", "line_items"}]}`; a bench-v0 gold file reads as one
document). Each file goes through `process_all`; results are matched to gold documents by page
range. One `DocResult` per gold document, plus one per result that matches none (a wrong split).
The JSON report's `items` section gives, per document with gold items, the item status and the
rows that differ (`rows_missing`, `rows_extra` with their descriptions), so an item list marked
verified that does not match the gold can be traced to its rows.
**Accepted wrong** widens to: a wrong field, a wrong document type, a wrong split, or a wrong
delivered quantity. A gold document with `fields: null` (a look-alike) is scored on its type and
decision only. A gold document with `scored_fields` is scored on those fields only (public datasets
that label a subset, bench-real).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import statistics
import sys
import threading
import time
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from pathlib import Path

import documind
from documind.evaluation.fields import COMPARATOR_VERSION, FIELD_TYPES, Outcome, pool, score_field
from documind.evaluation.manifests import canonical_sha256
from documind.evaluation.stats import bootstrap, rule_of_three
from documind.extraction.extract import ExtractionSettings
from documind.ocr.base import OcrEngineError
from documind.pdf import trust
from documind.pipeline.finalize import finalize
from documind.pipeline.process import InputRejected, LazyEngine, ocr_setup_id, process_all
from documind.sandbox import InProcess, Sandbox
from documind.suppliers import InMemorySuppliers

FIELDS = tuple(FIELD_TYPES)


class SplitRefused(RuntimeError):
    pass


class ManifestError(RuntimeError):
    pass


@dataclass(frozen=True)
class Entry:
    id: str
    path: str
    sha256: str
    split: str
    group: str
    type: str
    gold: str
    degradations: tuple[str, ...] = ()
    license: str = ""
    layout: str = "familiar"  # bench-v1: "heldout" for the test split's held-out layouts
    # bench-real: settings of the place the document comes from (its locale), applied over the
    # run's settings for this document only, e.g. {"decimal_hint": "none"} for rupiah receipts.
    settings: dict = field(default_factory=dict)


@dataclass
class DocResult:
    entry: Entry
    outcomes: list[Outcome]
    action: str  # accept | human_review | retake_photo | rejected
    reasons: list[str]
    path: str  # text_layer | scan_ocr | photo | rejected
    seconds: float
    items_status: str
    gold_rows: int
    predicted_rows: int
    matched_rows: int
    error: str | None = None
    # (calibrated confidence, value right?) for every field that came out with a value
    confidences: list[tuple[float, bool]] = field(default_factory=list)
    # bench-v1: the document's type (gold and routed), its pages, and whether a result covered
    # exactly its pages. `gold_kind` "none": a result that matches no real document.
    gold_kind: str = ""
    routed_kind: str = ""
    pages: tuple[int, int] | None = None
    matched: bool = True
    quantities_wrong: bool = False
    # Which item rows differ (a row is its amount, or "q:<quantity>" on a delivery note): gold rows
    # no result row matched, and result rows no gold row matched, with their descriptions.
    rows_missing: list[str] = field(default_factory=list)
    rows_extra: list[dict] = field(default_factory=list)
    # Item names on rows matched by amount (fix 3b): how many, how many read right, and each name
    # the name corrector changed, with the gold name.
    names_matched: int = 0
    names_right: int = 0
    names_corrected: list[dict] = field(default_factory=list)

    @property
    def wrong(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.wrong]

    @property
    def wrong_type(self) -> bool:
        return bool(self.gold_kind) and self.routed_kind != self.gold_kind

    @property
    def silent_error(self) -> bool:
        return self.action == "accept" and (
            bool(self.wrong) or self.wrong_type or not self.matched or self.quantities_wrong
        )

    @property
    def items_exact(self) -> bool:
        return self.matched_rows == self.gold_rows == self.predicted_rows

    @property
    def items_verified_but_wrong(self) -> bool:
        # Only where the gold lists the items: bench-v1's credit notes and long invoices have
        # none, and every row found there would otherwise count as wrong.
        return self.items_status == "verified" and self.gold_rows > 0 and not self.items_exact


def load_manifest(path: Path) -> list[Entry]:
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            raw = json.loads(line)
            raw["degradations"] = tuple(raw.get("degradations", ()))
            entries.append(Entry(**raw))
    ids = [e.id for e in entries]
    if len(set(ids)) != len(ids):
        raise ManifestError("duplicate document ids in the manifest")
    return entries


def check_integrity(entries: Sequence[Entry], root: Path) -> None:
    for e in entries:
        file = root / e.path
        if not file.is_file():
            raise ManifestError(f"{e.id}: missing file {e.path} (run scripts/make_bench_v*.py)")
        if hashlib.sha256(file.read_bytes()).hexdigest() != e.sha256:
            raise ManifestError(f"{e.id}: sha256 differs from the manifest: the file changed")


def run_manifest(
    manifest: Path,
    settings: ExtractionSettings,
    out: Path | None = None,
    final: bool = False,
    workers: int = 3,
    isolate: bool = True,  # parse files in the sandbox (docs/SANDBOX_DESIGN.md)
    reread: bool = True,
    root: Path | None = None,
    memory: InMemorySuppliers | None = None,
) -> Report:
    """`root`: the directory manifest paths are relative to; by default the repository root
    (the manifest lives in <root>/eval/manifests/). `memory` (ADR-0064): a supplier memory used
    and filled as a reviewer would: files run one at a time in manifest order, and every
    document that is not accepted (or is an exact text layer) is confirmed from its gold."""
    if memory is not None:
        workers = 1  # the memory depends on the order
    manifest = Path(manifest)
    root = root or manifest.resolve().parents[2]
    entries = load_manifest(manifest)
    splits = sorted({e.split for e in entries})
    if "test" in splits and not final:
        raise SplitRefused("this manifest has test documents: pass --final (the run is logged)")
    check_integrity(entries, root)
    if "test" in splits:
        log = root / "var" / "eval-runs.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now(dt.UTC).isoformat()} --final {manifest.name}\n")

    engine = LazyEngine()
    sandbox = Sandbox() if isolate else InProcess()
    started = time.perf_counter()
    done = Counter()
    lock = threading.Lock()

    def one(entry: Entry) -> list[DocResult]:
        results = _run_one(entry, root, settings, engine, reread, sandbox, memory)
        with lock:
            done["n"] += 1
            _progress(done["n"], len(entries), entry, results, time.perf_counter() - started)
        return results

    try:
        with ThreadPoolExecutor(max(1, workers)) as pool_:
            per_file = pool_.map(one, entries)
            docs = [d for file_docs in per_file for d in file_docs]
        ocr_version = engine.engine.version() if engine.engine is not None else None
    finally:
        engine.close()
        sandbox.close()
    meta = {
        "suite": manifest.stem,
        "splits": splits,
        "manifest_sha256": canonical_sha256(manifest),  # the same on every platform
        "config": _config(settings, reread, ocr_setup_id(engine.choice)),
        "config_sha256": hashlib.sha256(
            json.dumps(
                _config(settings, reread, ocr_setup_id(engine.choice)), sort_keys=True
            ).encode()
        ).hexdigest(),
        "versions": {
            "documind": documind.__version__,
            "python": platform.python_version(),
            "ocr": ocr_version,
            "comparators": COMPARATOR_VERSION,
        },
        "hardware": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpus": os.cpu_count(),
        },
        # ADR-0064: the supplier memory replayed in manifest order, and how many it knew at the end.
        "supplier_memory": None if memory is None else {"suppliers": len(memory)},
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "wall_seconds": round(time.perf_counter() - started, 1),
    }
    report = Report(meta, docs)
    if out is not None:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.with_suffix(".json").write_text(
            json.dumps(report.to_dict(), indent=1, ensure_ascii=False), encoding="utf-8"
        )
        out.with_suffix(".md").write_text(report.summary_markdown(), encoding="utf-8")
    return report


def _progress(k: int, n: int, entry: Entry, results: list[DocResult], elapsed: float) -> None:
    """One line per finished file on stderr, so a long run can be followed (and logged with
    `2> run.log`): when, how far, how long this file took, and the time left at this pace."""
    left = elapsed / k * (n - k)
    seconds = max((r.seconds for r in results), default=0.0)
    status = ",".join(sorted({r.action for r in results})) or "-"
    print(
        f"{dt.datetime.now():%H:%M:%S} [{k}/{n}] {entry.id} {status} {seconds:.0f}s"
        f" | elapsed {elapsed / 60:.1f} min, about {left / 60:.0f} min left",
        file=sys.stderr,
        flush=True,
    )


def gold_documents(gold: dict, entry: Entry) -> list[dict]:
    """bench-v1 gold as is; a bench-v0 gold file as one document of the entry's type."""
    if "documents" in gold:
        return gold["documents"]
    return [{"pages": None, "kind": entry.type, **gold}]


def _run_one(
    entry: Entry,
    root: Path,
    settings: ExtractionSettings,
    engine,
    reread: bool,
    sandbox,
    memory: InMemorySuppliers | None = None,
) -> list[DocResult]:
    golds = gold_documents(json.loads((root / entry.gold).read_text(encoding="utf-8")), entry)
    if entry.settings:
        settings = replace(settings, **entry.settings)
    started = time.perf_counter()
    try:
        results = process_all(
            (root / entry.path).read_bytes(),
            settings=settings,
            engine=engine,
            reread=reread,
            sandbox=sandbox,
        )
    except (InputRejected, OcrEngineError) as e:
        # A file DocuMind refuses, or an OCR call that failed (a Tesseract timeout on a busy
        # machine): every field of its documents counts as missed, and the run goes on.
        code = e.code if isinstance(e, InputRejected) else "ocr_failed"
        if code == "ocr_failed":
            print(f"OCR failed for {entry.id}: {e}", file=sys.stderr, flush=True)
        seconds = time.perf_counter() - started
        return [
            DocResult(
                entry,
                _outcomes(g, {}),
                "rejected",
                [code],
                "rejected",
                seconds,
                "absent",
                len(g.get("line_items", [])),
                0,
                0,
                code,
                gold_kind=g["kind"],
                routed_kind="rejected",
                pages=_pages(g),
            )  # fmt: skip
            for g in golds
        ]
    results = finalize(results, memory)
    seconds = (time.perf_counter() - started) / max(1, len(results))
    outputs = [r.to_dict(Path(entry.path).name) for r in results]
    by_pages: dict[tuple[int, int] | None, int] = {}
    for k, r in enumerate(results):
        span = (r.page_from or 1, r.page_to or 1)
        by_pages.setdefault(span, k)
    used: set[int] = set()
    docs = []
    for g in golds:
        k = by_pages.get(_pages(g)) if g.get("pages") else (0 if results else None)
        if k is None or k in used:
            docs.append(
                DocResult(
                    entry,
                    _outcomes(g, {}),
                    "missing",
                    ["no_result_for_these_pages"],
                    "missing",
                    0.0,
                    "absent",
                    len(g.get("line_items", [])),
                    0,
                    0,
                    gold_kind=g["kind"],
                    routed_kind="missing",
                    pages=_pages(g),
                    matched=False,
                )  # fmt: skip
            )
            continue
        used.add(k)
        docs.append(_scored(entry, g, results[k], outputs[k], seconds))
        if memory is not None and g.get("fields"):
            _confirm(memory, results[k], g["fields"], g.get("kind"))
    for k, (r, out) in enumerate(zip(results, outputs, strict=True)):
        if k not in used:  # a result covering pages that are not one real document
            docs.append(
                DocResult(
                    entry,
                    [],
                    out["decision"]["action"],
                    out["decision"]["reasons"],
                    r.path,
                    seconds,
                    out["line_items_status"],
                    0,
                    len(out["line_items"]),
                    0,
                    gold_kind="none",
                    routed_kind=out["document_type"]["kind"],
                    pages=(r.page_from or 1, r.page_to or 1),
                    matched=False,
                )  # fmt: skip
            )
    return docs


def _confirm(memory: InMemorySuppliers, result, gold_fields: dict, kind: str | None) -> None:
    """What a reviewer would confirm: a document sent to review is approved with the gold's
    values (and its true type); an accepted text layer is exact. An accepted OCR'd document and
    a retake teach the memory nothing."""
    action = result.extraction.decision.action
    if action == "human_review" or (action == "accept" and result.path == "text_layer"):
        memory.confirm(gold_fields.get("supplier_name"), gold_fields.get("document_number"), kind)


def _pages(gold: dict) -> tuple[int, int] | None:
    pages = gold.get("pages")
    return None if not pages else (int(pages[0]), int(pages[1]))


def _outcomes(gold: dict, predicted: dict) -> list[Outcome]:
    if gold.get("fields") is None:  # a look-alike: only its type and decision are scored
        return []
    # A dataset that labels only some fields (CORD: no date, no receipt number) lists them in
    # `scored_fields`; a value DocuMind reads for an unlabelled field is neither right nor wrong.
    names = [n for n in FIELDS if n in gold["scored_fields"]] if "scored_fields" in gold else FIELDS
    spaces = not gold.get("spaces_unreliable", False)
    return [
        score_field(n, (predicted.get(n) or {}).get("value"), gold["fields"].get(n), spaces)
        for n in names
    ]


def _row_key(item: dict, by_amount: bool) -> str | None:
    if by_amount:
        return None if item.get("amount") is None else _cents(item["amount"])
    q = item.get("quantity")
    return None if q is None else f"q:{Decimal(str(q)).normalize()}"


def _scored(entry: Entry, gold: dict, result, output: dict, seconds: float) -> DocResult:
    predicted = output["fields"]
    outcomes = _outcomes(gold, predicted)
    gold_items = gold.get("line_items", [])
    by_amount = any(i.get("amount") is not None for i in gold_items) or not gold_items
    gold_rows = Counter(k for i in gold_items if (k := _row_key(i, by_amount)) is not None)
    predicted_rows = Counter(
        k for i in output["line_items"] if (k := _row_key(i, by_amount)) is not None
    )
    missing = gold_rows - predicted_rows
    unmatched = predicted_rows - gold_rows
    extra = []
    for item in output["line_items"]:
        key = _row_key(item, by_amount)
        if key is not None and unmatched[key] > 0:
            unmatched[key] -= 1
            extra.append(
                {"row": key, "description": item.get("description"), "notes": item["notes"]}
            )
        elif key is None and gold_items:
            extra.append(
                {"row": None, "description": item.get("description"), "notes": item["notes"]}
            )
    names_matched, names_right, corrected = _names(
        gold_items, output["line_items"], by_amount, not gold.get("spaces_unreliable", False)
    )
    quantities_wrong = False
    if gold["kind"] == "delivery_note" and gold_items:
        quantities_wrong = [_row_key(i, False) for i in gold_items] != [
            _row_key(i, False) for i in output["line_items"]
        ]
    return DocResult(
        entry=entry,
        outcomes=outcomes,
        action=output["decision"]["action"],
        reasons=output["decision"]["reasons"],
        path=result.path,
        seconds=seconds,
        items_status=output["line_items_status"],
        gold_rows=sum(gold_rows.values()),
        predicted_rows=len(output["line_items"]),
        matched_rows=sum((gold_rows & predicted_rows).values()),
        confidences=[
            (predicted[o.field]["confidence"], bool(o.tp))
            for o in outcomes
            if o.field in predicted
            and predicted[o.field]["value"] is not None
            and predicted[o.field]["confidence"] is not None
        ],
        gold_kind=gold["kind"],
        routed_kind=output["document_type"]["kind"],
        pages=_pages(gold),
        quantities_wrong=quantities_wrong,
        rows_missing=sorted(missing.elements()),
        rows_extra=extra,
        names_matched=names_matched,
        names_right=names_right,
        names_corrected=corrected,
    )


def _same_name(a: str | None, b: str | None, spaces: bool = True) -> bool:
    join = " " if spaces else ""
    return join.join((a or "").casefold().split()) == join.join((b or "").casefold().split())


def _names(
    gold_items: list, predicted: list, by_amount: bool, spaces: bool = True
) -> tuple[int, int, list[dict]]:
    """Gold and result rows paired by row key in order: their names compared, ignoring case and
    spacing."""
    gold_by_key: dict[str, list] = {}
    for item in gold_items:
        if (key := _row_key(item, by_amount)) is not None:
            gold_by_key.setdefault(key, []).append(item.get("description"))
    matched = right = 0
    corrected = []
    for item in predicted:
        key = _row_key(item, by_amount)
        if key is None or not gold_by_key.get(key):
            continue
        truth = gold_by_key[key].pop(0)
        if truth is None:
            continue
        matched += 1
        ok = _same_name(item.get("description"), truth, spaces)
        right += ok
        if "name_corrected" in item["notes"]:
            read = " ".join(e["text"] for e in item["evidence"] if e["role"] == "description")
            corrected.append(
                {
                    "read": read,
                    "description": item.get("description"),
                    "gold": truth,
                    "right": ok,
                    "was_right": _same_name(read, truth, spaces),
                }
            )
    return matched, right, corrected


def _calibration_text(c: dict) -> str:
    if not c.get("fields"):
        return "- No field confidences."
    text = (
        f"- {c['fields']} fields with a value, {c['wrong']} wrong; ECE {_n(c['ece'])}, "
        f"AUROC {_n(c['auroc'])}."
    )
    if "threshold" in c:
        bound = (
            f" (95% upper bound {_n(c['upper_bound_95_if_zero'])}, rule of three)"
            if c.get("upper_bound_95_if_zero") is not None
            else ""
        )
        error = _n(c["error_rate_kept"])
        text += (
            f"\n- Threshold {c['threshold']}: {_n(c['coverage'])} of fields kept, "
            f"{c['wrong_among_kept']} wrong among them (error rate {error}){bound}."
        )
    return text


def _calibration(pairs: list[tuple[float, bool]], threshold) -> dict:
    """How well the field confidences mean what they say (Stage 4.2): expected calibration error
    (10 bins), AUROC (right vs wrong), and the threshold's coverage and error among kept fields."""
    if not pairs:
        return {"fields": 0}
    p = [c for c, _ in pairs]
    y = [r for _, r in pairs]
    n = len(p)
    ece = 0.0
    for k in range(10):
        lo, hi = k / 10, (k + 1) / 10
        sel = [i for i in range(n) if lo <= p[i] < hi or (k == 9 and p[i] == 1.0)]
        if sel:
            ece += (
                len(sel)
                / n
                * abs(sum(p[i] for i in sel) / len(sel) - sum(y[i] for i in sel) / len(sel))
            )
    right = [p[i] for i in range(n) if y[i]]
    wrong = [p[i] for i in range(n) if not y[i]]
    auroc = (
        sum((a > b) + 0.5 * (a == b) for a in right for b in wrong) / (len(right) * len(wrong))
        if right and wrong
        else None
    )
    out = {"fields": n, "wrong": len(wrong), "ece": _r(ece), "auroc": _r(auroc)}
    if threshold not in (None, "None"):
        t = float(threshold)
        kept = [i for i in range(n) if p[i] >= t]
        out["threshold"] = t
        out["coverage"] = _r(len(kept) / n)
        out["wrong_among_kept"] = sum(not y[i] for i in kept)
        out["error_rate_kept"] = _r(sum(not y[i] for i in kept) / len(kept)) if kept else None
        out["upper_bound_95_if_zero"] = (
            _r(rule_of_three(len(kept))) if kept and not out["wrong_among_kept"] else None
        )
    return out


def _cents(value: object) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def _config(settings: ExtractionSettings, reread: bool, ocr: str) -> dict:
    config = {k: str(v) for k, v in asdict(settings).items()}
    if not settings.proposers:  # added by ADR-0052: an empty list keeps earlier hashes
        del config["proposers"]
    config["reread"] = str(reread)
    config["ocr"] = ocr
    config["text_layer_check"] = trust.VERSION
    return config


@dataclass
class Report:
    meta: dict
    docs: list[DocResult] = field(default_factory=list)

    def metrics(self) -> dict:
        docs = self.docs
        per_field = {}
        for name in FIELDS:
            prf = pool(o for d in docs for o in d.outcomes if o.field == name)
            per_field[name] = {
                "tp": prf.tp,
                "fp": prf.fp,
                "fn": prf.fn,
                "tn": prf.tn,
                "precision": _r(prf.precision),
                "recall": _r(prf.recall),
                "f1": _r(prf.f1),
                "f1_ci95": _ci(bootstrap(docs, lambda s, n=name: _field_f1(s, n))),
                "wrong_value_rate": _r(prf.wrong_value_rate),
            }
        micro = pool(o for d in docs for o in d.outcomes)
        accepted = [d for d in docs if d.action == "accept"]
        silent = sum(d.silent_error for d in docs)
        files = Counter(d.entry.id for d in docs)
        split_wrong = {d.entry.id for d in docs if not d.matched}
        items_docs = [d for d in docs if d.gold_rows]
        matched = sum(d.matched_rows for d in items_docs)
        return {
            "documents": len(docs),
            "fields": per_field,
            "micro_f1": _r(micro.f1),
            "micro_f1_ci95": _ci(bootstrap(docs, _micro_f1)),
            "macro_f1": _r(_macro_f1(docs)),
            "macro_f1_ci95": _ci(bootstrap(docs, _macro_f1)),
            "wrong_value_rate": _r(micro.wrong_value_rate),
            "item_names": {
                "matched": sum(d.names_matched for d in docs),
                "right": sum(d.names_right for d in docs),
                "corrected": sum(len(d.names_corrected) for d in docs),
                "corrected_right": sum(c["right"] for d in docs for c in d.names_corrected),
                "right_to_wrong": sum(
                    c["was_right"] and not c["right"] for d in docs for c in d.names_corrected
                ),
            },
            "decisions": dict(Counter(d.action for d in docs)),
            "accept_rate": _r(len(accepted) / len(docs)) if docs else None,
            "accept_rate_ci95": _ci(
                bootstrap(docs, lambda s: sum(d.action == "accept" for d in s) / len(s))
            ),
            "safety": {
                "accepted": len(accepted),
                "accepted_with_a_wrong_field": silent,
                "upper_bound_95_if_zero": _r(rule_of_three(len(accepted))) if not silent else None,
                "line_items_verified_but_wrong": sum(d.items_verified_but_wrong for d in docs),
                # What the accepted-wrong count is made of (a document can count in several).
                "accepted_wrong_field": sum(d.action == "accept" and bool(d.wrong) for d in docs),
                "accepted_wrong_type": sum(d.action == "accept" and d.wrong_type for d in docs),
                "accepted_wrong_split": sum(d.action == "accept" and not d.matched for d in docs),
                "accepted_wrong_quantity": sum(
                    d.action == "accept" and d.quantities_wrong for d in docs
                ),
                "look_alikes_accepted": sum(
                    d.action == "accept" and d.gold_kind == "other" for d in docs
                ),
            },
            "files": {
                "files": len(files),
                "split_exact": len(files) - len(split_wrong),
                "documents_per_file_max": max(files.values()) if files else 0,
            },
            "routing": {
                gold: dict(Counter(d.routed_kind for d in docs if d.gold_kind == gold))
                for gold in sorted({d.gold_kind for d in docs if d.gold_kind})
            },
            "by_group": _breakdown(docs, lambda d: d.entry.group),
            "by_type": _breakdown(docs, lambda d: d.gold_kind or d.entry.type),
            "by_layout": _breakdown(docs, lambda d: d.entry.layout),
            "line_items": {
                "documents_with_items": len(items_docs),
                "documents_all_rows_exact": sum(d.items_exact for d in items_docs),
                "row_recall": _r(matched / sum(d.gold_rows for d in items_docs))
                if items_docs
                else None,
                "row_precision": _r(matched / sum(d.predicted_rows for d in items_docs))
                if sum(d.predicted_rows for d in items_docs)
                else None,
                "status": dict(Counter(d.items_status for d in docs)),
            },
            "by_path": {
                path: {
                    "documents": len(group),
                    "accepted": sum(d.action == "accept" for d in group),
                    "accepted_with_a_wrong_field": sum(d.silent_error for d in group),
                    "micro_f1": _r(_micro_f1(group)),
                    "seconds_median": _r(statistics.median(d.seconds for d in group)),
                }
                for path in sorted({d.path for d in docs})
                if (group := [d for d in docs if d.path == path])
            },
            "top_review_reasons": dict(
                Counter(r for d in docs if d.action != "accept" for r in d.reasons).most_common(8)
            ),
            "calibration": _calibration(
                [c for d in docs for c in d.confidences],
                self.meta.get("config", {}).get("min_field_confidence"),
            ),
            "seconds": {
                "mean": _r(statistics.mean(d.seconds for d in docs)) if docs else None,
                "median": _r(statistics.median(d.seconds for d in docs)) if docs else None,
            },
        }

    def errors(self) -> list[dict]:
        """Per-document error table: every wrong or missed value, and every rejection."""
        rows = []
        for d in self.docs:
            if d.error:
                rows.append({"id": d.entry.id, "field": "*", "error": d.error})
            if not d.matched or d.wrong_type or d.quantities_wrong:
                rows.append(
                    {
                        "id": d.entry.id,
                        "field": "*",
                        "pages": d.pages,
                        "kind": "wrong_split"
                        if not d.matched
                        else "wrong_type"
                        if d.wrong_type
                        else "wrong_quantity",
                        "gold_type": d.gold_kind,
                        "routed_type": d.routed_kind,
                        "action": d.action,
                    }
                )
            for o in d.outcomes:
                if o.fp or o.fn:
                    rows.append(
                        {
                            "id": d.entry.id,
                            "pages": d.pages,
                            "field": o.field,
                            "prediction": o.prediction,
                            "gold": o.gold,
                            "kind": "wrong" if o.wrong and o.fn else "extra" if o.fp else "missed",
                            "action": d.action,
                        }
                    )
        return rows

    def items(self) -> list[dict]:
        """Per document with gold items: the item status and exactly which rows differ, so an
        item list marked verified but not matching the gold can be traced to its rows."""
        return [
            {
                "id": d.entry.id,
                "pages": d.pages,
                "group": d.entry.group,
                "action": d.action,
                "status": d.items_status,
                "gold_rows": d.gold_rows,
                "predicted_rows": d.predicted_rows,
                "matched_rows": d.matched_rows,
                "exact": d.items_exact,
                "verified_but_wrong": d.items_verified_but_wrong,
                "rows_missing": d.rows_missing,
                "rows_extra": d.rows_extra,
                "names_corrected": d.names_corrected,
            }
            for d in self.docs
            if d.gold_rows
        ]

    def to_dict(self) -> dict:
        return {
            "meta": self.meta,
            "metrics": self.metrics(),
            "errors": self.errors(),
            "items": self.items(),
        }

    def summary_markdown(self) -> str:
        m, meta = self.metrics(), self.meta
        s = m["safety"]
        lines = [
            f"# {meta['suite']}: evaluation report",
            "",
            f"- {m['documents']} documents, splits {', '.join(meta['splits'])}; created "
            f"{meta['created']}; {meta['wall_seconds']} s.",
            f"- Manifest sha256 `{meta['manifest_sha256'][:16]}…`; config sha256 "
            f"`{meta['config_sha256'][:16]}…`; DocuMind {meta['versions']['documind']}, "
            f"OCR {meta['versions']['ocr']}, comparators "
            f"{meta['versions']['comparators']}.",
            "",
            "## Safety",
            "",
            f"- Accepted: {s['accepted']} of {m['documents']} "
            f"({_pct(m['accept_rate'])}, 95% CI {_pct_ci(m['accept_rate_ci95'])}).",
            f"- **Accepted with a wrong field: {s['accepted_with_a_wrong_field']}**"
            + (
                f" (95% upper bound {_pct(s['upper_bound_95_if_zero'])}, rule of three)."
                if s["upper_bound_95_if_zero"] is not None
                else "."
            ),
            f"- **Line items verified but wrong: {s['line_items_verified_but_wrong']}**.",
            f"- Item names on matched rows: {m['item_names']['right']} of "
            f"{m['item_names']['matched']} right; corrected {m['item_names']['corrected']} "
            f"({m['item_names']['corrected_right']} right after correction, "
            f"{m['item_names']['right_to_wrong']} right before and wrong after).",
            f"- Accepted wrong, by cause: field {s['accepted_wrong_field']}, document type "
            f"{s['accepted_wrong_type']}, split {s['accepted_wrong_split']}, delivered quantity "
            f"{s['accepted_wrong_quantity']}; look-alikes accepted {s['look_alikes_accepted']}.",
            f"- Files: {m['files']['files']}, split into exactly the right documents: "
            f"{m['files']['split_exact']}.",
            "",
            "## Fields",
            "",
            "| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for name, f in m["fields"].items():
            lines.append(
                f"| {name} | {f['tp']} | {f['fp']} | {f['fn']} | {f['tn']} | {_n(f['precision'])}"
                f" | {_n(f['recall'])} | {_n(f['f1'])} {_ci_text(f['f1_ci95'])}"
                f" | {_n(f['wrong_value_rate'])} |"
            )
        li = m["line_items"]
        lines += [
            "",
            f"Micro F1 {_n(m['micro_f1'])} {_ci_text(m['micro_f1_ci95'])}; macro F1 "
            f"{_n(m['macro_f1'])} {_ci_text(m['macro_f1_ci95'])}; wrong-value rate "
            f"{_n(m['wrong_value_rate'])}.",
            "",
            "## Line items (v0: amount-multiset matching)",
            "",
            f"- Documents with every row exact: {li['documents_all_rows_exact']} of "
            f"{li['documents_with_items']}; row recall {_n(li['row_recall'])}, row precision "
            f"{_n(li['row_precision'])}; status {li['status']}.",
            *[
                f"- Verified but wrong: `{x['id']}` pages {x['pages']} ({x['action']}): gold "
                f"rows not found {x['rows_missing']}, rows not in the gold "
                f"{[r['row'] for r in x['rows_extra']]}."
                for x in self.items()
                if x["verified_but_wrong"]
            ],
            "",
            "## Field confidence (calibration)",
            "",
            _calibration_text(m["calibration"]),
            "",
            "## By reading path",
            "",
            "| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |",
            "|---|---|---|---|---|---|",
        ]
        for path, p in m["by_path"].items():
            lines.append(
                f"| {path} | {p['documents']} | {p['accepted']} | "
                f"{p['accepted_with_a_wrong_field']} | {_n(p['micro_f1'])} | "
                f"{p['seconds_median']} |"
            )
        lines += ["", "## By group", "", *_breakdown_table(m["by_group"], "Group")]
        lines += ["", "## By document type", "", *_breakdown_table(m["by_type"], "Type")]
        if len(m["by_layout"]) > 1:
            lines += ["", "## Familiar vs held-out layouts", ""]
            lines += _breakdown_table(m["by_layout"], "Layout")
        lines += ["", "## Routing (gold type: routed types)", ""]
        lines += [f"- {gold}: {routed}" for gold, routed in m["routing"].items()]
        lines += [
            "",
            f"Decisions: {m['decisions']}. Top review reasons: {m['top_review_reasons']}.",
            "",
            f"Errors listed per document in the JSON report: {len(self.errors())}.",
            "",
        ]
        return "\n".join(lines)


def _breakdown(docs: Sequence[DocResult], key) -> dict:
    out = {}
    for name in sorted({key(d) for d in docs}):
        group = [d for d in docs if key(d) == name]
        accepted = sum(d.action == "accept" for d in group)
        wrong = sum(d.silent_error for d in group)
        out[name] = {
            "documents": len(group),
            "accepted": accepted,
            "accepted_wrong": wrong,
            "micro_f1": _r(_micro_f1(group)),
            "routed_right": sum(not d.wrong_type for d in group if d.gold_kind != "none"),
            "items_verified": sum(d.items_status == "verified" for d in group),
            "upper_bound_95_if_zero": _r(rule_of_three(accepted))
            if accepted and not wrong
            else None,
        }
    return out


def _breakdown_table(rows: dict, title: str) -> list[str]:
    lines = [
        f"| {title} | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | "
        "Items verified |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, r in rows.items():
        lines.append(
            f"| {name} | {r['documents']} | {r['routed_right']} | {r['accepted']} | "
            f"{r['accepted_wrong']} | {_n(r['micro_f1'])} | {r['items_verified']} |"
        )
    return lines


def _field_f1(docs: Sequence[DocResult], name: str) -> float | None:
    return pool(o for d in docs for o in d.outcomes if o.field == name).f1


def _micro_f1(docs: Sequence[DocResult]) -> float | None:
    return pool(o for d in docs for o in d.outcomes).f1


def _macro_f1(docs: Sequence[DocResult]) -> float | None:
    scores = [f for name in FIELDS if (f := _field_f1(docs, name)) is not None]
    return sum(scores) / len(scores) if scores else None


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def _ci(ci: tuple[float, float] | None) -> list[float] | None:
    return None if ci is None else [round(ci[0], 4), round(ci[1], 4)]


def _n(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def _ci_text(ci: list[float] | None) -> str:
    return "" if ci is None else f"[{ci[0]:.3f}, {ci[1]:.3f}]"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def _pct_ci(ci: list[float] | None) -> str:
    return "—" if ci is None else f"{100 * ci[0]:.1f}–{100 * ci[1]:.1f}%"
