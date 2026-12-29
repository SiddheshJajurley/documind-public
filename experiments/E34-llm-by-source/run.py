"""E34: is the local LLM only trustworthy on exact text? (ADR-0079)

    python experiments/E34-llm-by-source/run.py --data <folder with var/> --step gaps
    python experiments/E34-llm-by-source/run.py --data <folder with var/> --step ask

Asks the LLM (fill mode) about documents where the rules leave a gap, and scores each value it
fills, separately for a PDF's own text and for words read by OCR. Development and train documents
only: no frozen test split, and not the held-out half of the ZUGFeRD set.

`gaps` (no LLM): rules alone on every document, and which ones have a gap; writes docs.json.
`ask`: the sampled documents with the LLM, one line per document in answers.jsonl (resumable),
then the report. DOCUMIND_LLM_URL points at the server.
OCR words are replayed from var/calibration, so nothing is read twice.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import sys
import time
import zipfile
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from documind.domain.geometry import BBox
from documind.evaluation.fields import FIELD_TYPES, score_field
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token, tokens_from_text_layer

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
# Documents asked per set, spread over its groups (a supplier, a template, an invoice).
SAMPLE = {"unseen": 12, "zugferd": 24, "invoice2data": 12, "bench_text": 10,
          "fatura": 24, "cord": 16, "scans": 16, "photos": 12, "bench_ocr": 12}  # fmt: skip
WEB = "var/datasets/web-invoices"


def pack(tokens) -> list:
    return [[t.text, t.box.x0, t.box.y0, t.box.x1, t.box.y1, t.agreement, t.method] for t in tokens]


def unpack(rows: list) -> list[Token]:
    return [Token(f"t{i}", r[0], BBox(*r[1:5]), r[5], r[6]) for i, r in enumerate(rows)]


def pdf_doc(name: str, group: str, data: bytes, gold: dict, kind: str) -> dict | None:
    import pypdfium2

    from documind.pdf.text_layer import read_pdf_page

    if len(pypdfium2.PdfDocument(data)) != 1:
        return None
    gray, words = read_pdf_page(data, 0, 200)
    if not words:
        return None
    h, w = gray.shape
    tokens = tokens_from_text_layer(words, w, h)
    return dict(set=kind, id=name, group=group, size=[w, h], tokens=pack(tokens), gold=gold,
                source="text", hint=None, order="DMY")  # fmt: skip


def text_documents(root: Path) -> list[dict]:
    from documind.synth.invoice_unseen import make_unseen_invoice

    docs = []
    for seed in range(5100, 5130):  # not E06's seeds
        u = make_unseen_invoice(seed)
        docs.append(pdf_doc(f"unseen-{seed}", f"unseen-{seed}", u.pdf, u.gold, "unseen"))
    split = json.loads((root / "var/web-fixes/zug-split.json").read_text(encoding="utf-8"))
    files = {p.relative_to(root / WEB / "zugferd").as_posix(): p
             for p in (root / WEB / "zugferd").rglob("*.pdf")}  # fmt: skip
    for g in split["dev"]:
        path = files.get(g["file"]) or next(
            (p for name, p in files.items() if name.endswith(g["file"])), None
        )
        if path is None:
            continue
        gold = {"document_number": g["number"], "supplier_name": g["supplier"],
                "date": dt.datetime.strptime(g["date"], "%Y%m%d").date().isoformat(),
                "currency": g["currency"], "subtotal": g["subtotal"], "tax": g["tax"],
                "total": g["total"]}  # fmt: skip
        docs.append(pdf_doc(g["file"], (g["supplier"] or "").lower(), path.read_bytes(), gold,
                            "zugferd"))  # fmt: skip
    for path in sorted((root / WEB / "invoice2data/tests/compare").glob("*.json")):
        pdf = path.with_suffix(".pdf")
        truth = json.loads(path.read_text(encoding="utf-8"))
        truth = truth[0] if isinstance(truth, list) else truth
        if not pdf.exists() or not truth:
            continue
        gold = {"document_number": truth.get("invoice_number"), "total": truth.get("amount"),
                "date": str(truth["date"])[:10] if truth.get("date") else None,
                "currency": truth.get("currency"), "subtotal": truth.get("amount_untaxed")}  # fmt: skip  # noqa: E501
        gold = {k: str(v) for k, v in gold.items() if v is not None}
        docs.append(pdf_doc(path.stem, path.stem, pdf.read_bytes(), gold, "invoice2data"))
    return [d for d in docs if d]


FATURA = ("fatura_train", "fatura_train_extra", "fatura_train_more")  # 30 train templates


def fatura_golds(real, cache: Path) -> dict:
    """Gold for every cached FATURA train invoice, from its annotation."""
    out = {}
    with zipfile.ZipFile(real.FATURA_ZIP) as z:
        for name in FATURA:
            for line in (cache / f"{name}.jsonl").open(encoding="utf-8"):
                key = json.loads(line)["key"]
                t, i = (int(x[1:]) for x in key.split("-")[2:4])
                path = (
                    f"{real.FATURA_ROOT}/Annotations/Original_Format/Template{t}_Instance{i}.json"
                )
                gold = real.fatura_gold(json.loads(z.read(path)))["fields"]
                out[name, key] = ("fatura", f"template-{t:02d}", gold)
    return out


def cached_documents(root: Path) -> list[dict]:
    sys.path.insert(0, str(HERE.parents[1] / "scripts"))
    path = HERE.parents[1] / "scripts" / "build_calibration.py"
    spec = importlib.util.spec_from_file_location("build_calibration", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    build.ROOT = root
    build.bench.scan_pdf = lambda *_: b""  # only the gold is needed: the words are cached
    for module in (build.real, build.bench, build.e18, build.e25):
        for name, value in vars(module).items():
            if isinstance(value, Path) and value.is_relative_to(HERE.parents[1]):
                setattr(module, name, root / value.relative_to(HERE.parents[1]))
    cache = root / "var/calibration/tesseract+rapid-w2/v2"
    golds: dict[tuple[str, str], tuple[str, str, dict]] = {}
    for name, kind, docs in (("scans", "scans", build.scan_docs), ("photos", "photos", build.photo_docs),  # noqa: E501
                             ("cord_train", "cord", build.cord_train_docs)):  # fmt: skip
        for d in docs():
            golds[name, d["key"]] = (kind, d["group"], d["fields"])
    golds |= fatura_golds(build.real, cache)
    manifest = root / "eval/manifests/bench-v1-dev.jsonl"
    for line in manifest.read_text().splitlines():
        e = json.loads(line)
        whole = json.loads((root / e["gold"]).read_text())["documents"]
        if e["group"] != "hostile" and len(whole) == 1 and whole[0]["fields"]:
            golds["bench_v1_dev", e["id"]] = ("bench", e["id"], whole[0]["fields"])
    out = []
    for name in ("scans", "photos", "cord_train", *FATURA, "bench_v1_dev"):
        for line in (cache / f"{name}.jsonl").open(encoding="utf-8"):
            record = json.loads(line)
            known, results = golds.get((name, record["key"])), record["results"]
            if known is None or len(results) != 1:
                continue
            o = results[0]["out"]
            if (o["source"].get("page_to") or 1) != 1 or not o.get("words"):
                continue
            size = o.get("page_size") or [1654, 2339]
            w, h = (size["width"], size["height"]) if isinstance(size, dict) else size
            text = o["source"]["path"] == "text_layer"
            kind = known[0]
            if kind == "bench":
                kind = "bench_text" if text else "bench_ocr"
            out.append(dict(
                set=kind, id=record["key"], group=known[1], size=[w, h], gold=known[2],
                source="text" if text else "ocr", order="DMY",
                hint="none" if kind == "cord" else None,
                tokens=[[x["text"], x["bbox"]["x0"] * w, x["bbox"]["y0"] * h, x["bbox"]["x1"] * w,
                         x["bbox"]["y1"] * h, x["ocr_agreement"], x["read_by"]] for x in o["words"]],  # noqa: E501
            ))  # fmt: skip
    return out


def read(doc: dict, mode: str) -> dict:
    settings = replace(SETTINGS, llm_mode=mode, decimal_hint=doc["hint"])
    x = extract_fields(unpack(doc["tokens"]), *doc["size"], settings)
    values = {n: None if f.value is None else str(f.value) for n, f in x.fields.items()}
    return dict(values=values, reasons={n: list(f.review_reasons) for n, f in x.fields.items()},
                action=x.decision.action, kind=x.document_type.kind, llm=x.llm)  # fmt: skip


def verdict(doc: dict, name: str, value: str | None) -> str:
    if name not in doc["gold"] or name not in FIELD_TYPES:
        return "unscored"
    o = score_field(name, value, doc["gold"][name])
    return "right" if o.tp else "wrong" if value is not None else "missed" if o.fn else "right"


def gaps(root: Path) -> None:
    from documind.extraction import extract

    seen: list[tuple] = []
    original = extract._gaps
    extract._gaps = lambda *a, **k: seen.append(original(*a, **k)) or seen[-1]
    docs, started = text_documents(root) + cached_documents(root), time.time()
    chosen = []
    count: Counter = Counter()
    by_set = defaultdict(list)
    for d in docs:
        d["off"] = read(d, "off")
        d["gaps"] = list(seen[-1])
        count[d["set"], "all"] += 1
        # A gap only matters when a value is known to be there, or known not to be.
        scored = [g for g in d["gaps"] if g in d["gold"]]
        if scored:
            count[d["set"], "with a scored gap"] += 1
            by_set[d["set"]].append(d)
    for name, found in by_set.items():
        groups = defaultdict(list)
        for d in sorted(found, key=lambda d: d["id"]):
            groups[d["group"]].append(d)
        picked = []
        while len(picked) < min(SAMPLE[name], len(found)):
            for g in groups.values():
                if g and len(picked) < SAMPLE[name]:
                    picked.append(g.pop(0))
        chosen += picked
        count[name, "asked"] = len(picked)
    OUT.mkdir(exist_ok=True)
    (OUT / "docs.json").write_text(json.dumps(chosen, default=str), encoding="utf-8")
    for k, v in sorted(count.items()):
        print(*k, v)
    print("to ask:", len(chosen), "| seconds", round(time.time() - started))


def ask() -> None:
    from documind.llm.client import LlmClient

    # Accuracy is measured here, not speed: a busy laptop must not turn an answer into an error.
    LlmClient.__init__.__defaults__ = (1200.0,)
    docs = json.loads((OUT / "docs.json").read_text(encoding="utf-8"))
    path = OUT / "answers.jsonl"
    done = {}
    if path.exists():
        done = {(r["set"], r["id"]): r for r in map(json.loads, path.open(encoding="utf-8"))}
    # Sets in turn, so that an interrupted run still covers all of them.
    order = sorted(
        range(len(docs)), key=lambda i: sum(d["set"] == docs[i]["set"] for d in docs[:i])
    )
    started, count = time.time(), 0
    todo = [docs[i] for i in order if (docs[i]["set"], docs[i]["id"]) not in done]
    with path.open("a", encoding="utf-8") as f:
        for d in todo:
            on = read(d, "fill")
            count += 1
            if (on["llm"] or {}).get("error"):  # asked again on the next run
                print(
                    f"[{count}/{len(todo)}] {d['set']} {d['id']} {on['llm']['error']}", flush=True
                )
                continue
            filled = [n for n, u in (on["llm"] or {}).get("used", {}).items() if u == "filled"]
            row = dict(set=d["set"], id=d["id"], group=d["group"], source=d["source"], on=on,
                       off=d["off"], gaps=d["gaps"],
                       filled={n: verdict(d, n, on["values"][n]) for n in filled},
                       before={n: verdict(d, n, v) for n, v in d["off"]["values"].items()},
                       after={n: verdict(d, n, v) for n, v in on["values"].items()},
                       gold=d["gold"])  # fmt: skip
            f.write(json.dumps(row, default=str) + "\n")
            f.flush()
            left = (time.time() - started) / count * (len(todo) - count) / 60
            print(f"[{count}/{len(todo)}] {d['set']} {d['id']} {row['filled']} "
                  f"{on['llm'] and on['llm'].get('seconds')}s | about {left:.0f} min left", flush=True)  # fmt: skip  # noqa: E501
    report()


def report() -> None:
    rows = [json.loads(x) for x in (OUT / "answers.jsonl").open(encoding="utf-8")]
    lines = []
    for key in ("source", "set"):
        for value in sorted({r[key] for r in rows}):
            mine = [r for r in rows if r[key] == value]
            fills = Counter(v for r in mine for v in r["filled"].values())
            seconds = sorted(r["on"]["llm"]["seconds"] for r in mine if r["on"]["llm"])
            unflagged = sum(
                v == "wrong" and not r["on"]["reasons"][n]
                for r in mine for n, v in r["filled"].items()
            )  # fmt: skip
            accepted = sum(
                r["on"]["action"] == "accept" and "wrong" in r["after"].values() for r in mine
            )
            lines.append(dict(by=key, name=value, documents=len(mine), **{
                k: fills[k] for k in ("right", "wrong", "unscored")},
                wrong_not_flagged=unflagged, accepted_with_wrong=accepted,
                fields=dict(Counter(f"{n}:{v}" for r in mine for n, v in r["filled"].items())),
                seconds_median=seconds[len(seconds) // 2] if seconds else None))  # fmt: skip
    (OUT / "report.json").write_text(json.dumps(lines, indent=1))
    for x in lines:
        print(json.dumps(x))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--step", choices=("gaps", "ask", "report"), required=True)
    args = parser.parse_args()
    {"gaps": lambda: gaps(args.data.resolve()), "ask": ask, "report": report}[args.step]()
