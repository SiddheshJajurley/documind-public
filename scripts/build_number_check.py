"""Evidence for the OCR'd identifier check and supplier memory (docs/OCR_IDENTIFIERS_DESIGN.md).

    python scripts/build_number_check.py collect  # OCR the extra train documents (resumable)
    python scripts/build_number_check.py prove    # the number check's proof; supplier replay

Train and dev data only; never a test split. The extra documents are read through the full
pipeline and cached next to the calibration cache (`var/calibration/<setup>/v2/`), so ADR-0062's
calibrator can be refit on the same rows later:
- **FATURA train:** 16 more invoices per train template, disjoint from the 4 the calibration
  already reads (`fatura_train_more`);
- **synthetic scans:** invoices with seeds 9000-9033 under the six E15 damages
  (`scans_more`); no benchmark uses these seeds.
"""

from __future__ import annotations

import importlib.util
import json
import random
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bc = _load("build_calibration", ROOT / "scripts" / "build_calibration.py")
real, bench, e18 = bc.real, bc.bench, bc.e18

FATURA_MORE = 16  # extra invoices per FATURA train template
FATURA_EXTRA = 10  # a second batch, when the first fell short of the proof (ADR-0064)
SCAN_SEEDS = range(9000, 9034)  # 34 invoices x 6 damages = 204 scans


def fatura_more_docs(batch: str = "more") -> list[dict]:
    """More images per FATURA train template, none among the calibration's 4: 16 in the first
    batch ("more"), 10 in the second ("extra", also disjoint from the first)."""
    used = {d["key"] for d in bc.fatura_train_docs()}
    count, seed = FATURA_MORE, "fatura-numcheck"
    if batch == "extra":
        used |= {d["key"] for d in fatura_more_docs()}
        count, seed = FATURA_EXTRA, "fatura-numcheck-extra"
    docs = []
    with zipfile.ZipFile(real.FATURA_ZIP) as z:
        for t in real.fatura_templates()["train"]:
            rng = random.Random(f"{seed}-{t}")
            picked = 0
            for i in rng.sample(range(200), 200):
                key = f"fatura-train-t{t:02d}-i{i:03d}"
                if key in used:
                    continue
                stem = f"Template{t}_Instance{i}"
                annotation = json.loads(
                    z.read(f"{real.FATURA_ROOT}/Annotations/Original_Format/{stem}.json")
                )
                docs.append(
                    {
                        "key": key,
                        "group": f"fatura-template-{t:02d}",
                        "order": i,
                        "data": z.read(f"{real.FATURA_ROOT}/images/{stem}.jpg"),
                        "fields": real.fatura_gold(annotation)["fields"],
                    }
                )
                picked += 1
                if picked == count:
                    break
    return docs


def scan_more_docs() -> list[dict]:
    return [
        {
            "key": f"invoice-{seed}-{condition.name}",
            "group": f"invoice-{seed}",
            "data": bench.scan_pdf(seed, condition),
            "fields": {
                k: (str(v) if v is not None else None)
                for k, v in e18.truth_of_invoice(seed).items()
            },
        }
        for condition in e18.E15_CONDITIONS
        for seed in SCAN_SEEDS
    ]


def collect() -> None:
    bc.log("collect: FATURA train, 16 more per template")
    bc.outputs("fatura_train_more", fatura_more_docs())
    bc.log("collect: FATURA train, a second batch of 10 per template")
    bc.outputs("fatura_train_extra", fatura_more_docs("extra"))
    bc.log("collect: synthetic scans, seeds 9000-9033")
    bc.outputs("scans_more", scan_more_docs())
    bc.log("collect: done")


# --- the proof ---------------------------------------------------------------------------------

PROOF_SOURCES = (
    "fatura_train",
    "fatura_train_more",
    "fatura_train_extra",
    "scans",
    "scans_more",
    "bench_dev",
    "photos",
)
OUT = ROOT / "src" / "documind" / "lexicon" / "identifier_check.json"
REPORT = ROOT / "var" / "numcheck" / "report.json"


def cached(name: str) -> dict[str, list[dict]]:
    """A cache file as it is: never starts OCR (the collection may still be running)."""
    path = bc.CACHE / bc.setup_name() / "v2" / f"{name}.jsonl"
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line:
                record = json.loads(line)
                out[record["key"]] = record["results"]
    return out


def golds(name: str) -> list[dict]:
    """The documents of a source, with their gold, without reading any file's OCR."""
    makers = {
        "fatura_train": bc.fatura_train_docs,
        "fatura_train_more": fatura_more_docs,
        "fatura_train_extra": lambda: fatura_more_docs("extra"),
        "scans": bc.scan_docs,
        "scans_more": scan_more_docs,
        "bench_dev": bc.bench_docs,
        "photos": bc.photo_docs,
    }
    return makers[name]()


def readers_agree(features: dict | None) -> bool:
    """The check's first condition, from the cached confidence features: every view agrees and
    the second engine neither disagreed nor missed. The features cannot tell a word with no
    second-engine verdict; the extraction code refuses those, so the code passes a subset."""
    return bool(features) and (
        features["agreement_min"] >= 1.0
        and features["engine_disagrees"] == 0
        and features["engine_missed"] == 0
    )


def number_rows() -> list[dict]:
    from documind.evaluation.fields import score_field  # noqa: PLC0415
    from documind.extraction.identifiers import identifier_shaped  # noqa: PLC0415

    rows = []
    for source in PROOF_SOURCES:
        outputs = cached(source)
        for doc in golds(source):
            gold = doc["fields"].get("document_number")
            results = outputs.get(doc["key"], [])[:1]
            if gold is None or not results:
                continue
            result = results[0]
            value = (result["out"]["fields"].get("document_number") or {}).get("value")
            if value is None or result["domain"] == "text_layer":
                continue
            ok = score_field("document_number", value, gold).tp == 1
            passes = readers_agree(result["features"].get("document_number")) and (
                identifier_shaped(value)
            )
            rows.append({"source": source, "key": doc["key"], "domain": result["domain"],
                         "ok": ok, "passes": passes})  # fmt: skip
    return rows


def proof(rows: list[dict]) -> dict:
    """Per domain: the numbers that pass, the wrong ones among them and the 95% upper bound.
    Receipts are never proven here: their fields are reviewed anyway until receipt_ocr has a
    confidence bar (ADR-0062), so the check would only add an untested path."""
    out = {}
    for domain in ("invoice_ocr", "receipt_ocr", "other_ocr"):
        mine = [r for r in rows if r["domain"] == domain]
        passing = [r for r in mine if r["passes"]]
        wrong = sum(not r["ok"] for r in passing)
        bound = bc.upper_bound(wrong, len(passing)) if passing else 1.0
        out[domain] = {
            "numbers": len(mine),
            "wrong": sum(not r["ok"] for r in mine),
            "passing": len(passing),
            "wrong_passing": wrong,
            "upper_bound_95": round(bound, 5),
            "proven": domain != "receipt_ocr" and bound <= bc.ERROR_TARGET,
        }
    return out


def replay_suppliers() -> dict:
    """Supplier memory on FATURA train: one template is one supplier, its invoices in instance
    order. Each is confirmed from its gold after it is seen (all are OCR'd, so all reviewed)."""
    from documind.evaluation.fields import score_field  # noqa: PLC0415
    from documind.suppliers import InMemorySuppliers, number_key, supplier_key  # noqa: PLC0415

    docs = []
    for source in ("fatura_train", "fatura_train_more", "fatura_train_extra"):
        outputs = cached(source)
        docs += [(d, outputs[d["key"]][0]) for d in golds(source) if outputs.get(d["key"])]
    docs.sort(key=lambda d: (d[0]["group"], int(d[0]["key"].rsplit("-i", 1)[1])))
    memory = InMemorySuppliers()
    counts = dict.fromkeys(
        ("documents", "names_read", "wrong_names", "known_and_agreed", "lifted_right",
         "lifted_wrong", "wrong_names_stopped", "duplicates_flagged"), 0)  # fmt: skip
    counts["documents"] = len(docs)
    lifted_wrong = []
    for doc, result in docs:
        out, gold = result["out"], doc["fields"]
        value = (out["fields"].get("supplier_name") or {}).get("value")
        key = supplier_key(value) or ""
        if value is not None and gold.get("supplier_name") is not None:
            counts["names_read"] += 1
            ok = score_field("supplier_name", value, gold["supplier_name"]).tp == 1
            counts["wrong_names"] += not ok
            if readers_agree(result["features"].get("supplier_name")) and memory.known(key):
                counts["known_and_agreed"] += 1
                counts["lifted_right" if ok else "lifted_wrong"] += 1
                if not ok:
                    lifted_wrong.append({"key": doc["key"], "read": value})
            elif not ok:
                counts["wrong_names_stopped"] += 1
        number = (out["fields"].get("document_number") or {}).get("value")
        past = {number_key(n) for n in memory.numbers(key)}
        counts["duplicates_flagged"] += bool(number) and number_key(number) in past
        memory.confirm(gold.get("supplier_name"), gold.get("document_number"))
    counts["suppliers"] = len(memory)
    counts["lifted_wrong_examples"] = lifted_wrong[:10]
    return counts


def prove() -> None:
    rows = number_rows()
    domains = proof(rows)
    sources = {s: sum(r["source"] == s for r in rows) for s in PROOF_SOURCES}
    report = {
        "number_check": domains,
        "rows_by_source": sources,
        "wrong_numbers": [
            {k: r[k] for k in ("source", "key", "domain", "passes")} for r in rows if not r["ok"]
        ],
        "supplier_memory_replay": replay_suppliers(),
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    about = (
        "ADR-0064: where the OCR'd identifier check is proven (95% upper bound of the error "
        "among passing numbers at most 0.5%); written by scripts/build_number_check.py"
    )
    learned = {"about": about, "ocr": bc.setup_name(), "sources": sources, "domains": domains}
    OUT.write_text(json.dumps(learned, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "prove"
    if command == "collect":
        collect()
    elif command == "prove":
        prove()
    else:
        raise SystemExit(f"unknown command {command!r}: collect or prove")
