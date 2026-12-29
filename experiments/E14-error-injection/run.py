"""E14: if one value is read wrong, which rule notices? (Stage 3.2, docs/ERROR_INJECTION_DESIGN.md)

    python experiments/E14-error-injection/run.py

1. 60 documents the system gets fully right: 40 invoices (seeds 6000-6039), 20 receipts
   (6100-6119), text layer, all fields correct and accepted.
2. One realistic error injected into the words, as if OCR had read it wrong with full
   confidence (the text layer's own method: no uncertainty reason can fire).
3. Extraction again on the corrupted words (labels, resolver, decimal repair, rules, review).
4. Each case is scored:
   - `unaffected`: the output value is still right (the error was ignored or repaired);
   - `caught_on_field`: the wrong value comes out with a review reason on that field;
   - `caught_elsewhere`: the document goes to review, but the wrong field itself is not flagged;
   - `SILENT_WRONG`: the document is **accepted** with a wrong value;
   - `SILENT_MISSING`: the document is accepted without a value the page prints (the error
     made it unreadable, and nothing asked for it).
   Plus the rules that newly fail, for the per-rule table.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import random
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from documind.evaluation.fields import score_field
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token, tokens_from_text_layer
from documind.pdf.text_layer import read_pdf_page
from documind.synth.invoice import make_invoice
from documind.synth.pdf import money
from documind.synth.receipt import make_receipt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "output"
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
CONFUSIONS = {"1": "7", "7": "1", "3": "8", "8": "3", "5": "6", "6": "5", "0": "8", "4": "9",
              "9": "4", "2": "7"}  # fmt: skip
LETTERS = {"i": "l", "l": "i", "e": "c", "c": "e", "o": "a", "a": "o", "n": "m", "m": "n",
           "r": "n", "u": "v", "t": "f", "s": "5"}  # fmt: skip
MONEY = ("subtotal", "tax", "total", "amount_paid")
GOLD_FIELDS = ("supplier_name", "document_number", "date", "due_date", "subtotal", "tax", "total",
               "amount_paid")  # fmt: skip


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bench = _load("make_bench_v0", ROOT / "scripts" / "make_bench_v0.py")


@dataclass
class Doc:
    id: str
    tokens: list[Token]
    size: tuple[float, float]
    gold: dict
    clean: object  # the clean Extraction


def base_documents() -> list[Doc]:
    docs = []
    for kind, make, seeds, gold_of in (
        ("invoice", make_invoice, range(6000, 6040), bench.invoice_gold),
        ("receipt", make_receipt, range(6100, 6120), bench.receipt_gold),
    ):
        for seed in seeds:
            gray, words = read_pdf_page(make(seed).pdf, 0, 200)
            h, w = gray.shape
            tokens = tokens_from_text_layer(words, w, h)
            gold = gold_of(seed)["fields"]
            x = extract_fields(tokens, w, h, SETTINGS)
            docs.append(Doc(f"{kind}-{seed}", tokens, (w, h), gold, x))
    return docs


# --- errors on one token's text ----------------------------------------------------------------


def digit_confusion(text: str, rng: random.Random) -> str | None:
    spots = [i for i, c in enumerate(text) if c in CONFUSIONS]
    if not spots:
        return None
    i = rng.choice(spots)
    return text[:i] + CONFUSIONS[text[i]] + text[i + 1 :]


def transpose(text: str, rng: random.Random) -> str | None:
    spots = [
        i
        for i in range(len(text) - 1)
        if text[i].isdigit() and text[i + 1].isdigit() and text[i] != text[i + 1]
    ]
    if not spots:
        return None
    i = rng.choice(spots)
    return text[:i] + text[i + 1] + text[i] + text[i + 2 :]


def digit_dropped(text: str, rng: random.Random) -> str | None:
    spots = [i for i, c in enumerate(text) if c.isdigit()]
    if len(spots) < 3:
        return None
    i = rng.choice(spots[:-2])  # not the cents: "176.00", not "1476.0"
    return text[:i] + text[i + 1 :]


def point_lost(text: str, rng: random.Random) -> str | None:
    return text.replace(".", "") if text.count(".") == 1 else None


def times_ten(text: str, rng: random.Random) -> str | None:
    value = Decimal(text.replace(",", "")) if re.fullmatch(r"[\d,]+\.\d\d", text) else None
    return money(value * 10) if value is not None else None


def letter_changed(text: str, rng: random.Random) -> str | None:
    spots = [i for i, c in enumerate(text) if c.lower() in LETTERS]
    if not spots:
        return None
    i = rng.choice(spots)
    new = LETTERS[text[i].lower()]
    return text[:i] + (new.upper() if text[i].isupper() else new) + text[i + 1 :]


def _date_text(text: str):
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", text)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def day_month_swap(text: str, rng: random.Random) -> str | None:
    d = _date_text(text)
    if d is None or d[0] == d[1] or d[0] > 12:
        return None
    return f"{d[1]:02d}/{d[0]:02d}/{d[2]}"


def one_day_off(text: str, rng: random.Random) -> str | None:
    d = _date_text(text)
    if d is None:
        return None
    day = dt.date(d[2], d[1], d[0]) + dt.timedelta(days=1)
    return f"{day:%d/%m/%Y}"


ERRORS = {
    "digit_confusion": (digit_confusion, (*MONEY, "item", "date", "due_date", "document_number")),
    "digits_swapped": (transpose, (*MONEY, "item", "document_number")),
    "digit_dropped": (digit_dropped, (*MONEY, "item")),
    "point_lost": (point_lost, (*MONEY, "item")),
    "times_ten": (times_ten, (*MONEY, "item")),
    "day_month_swapped": (day_month_swap, ("date", "due_date")),
    "one_day_off": (one_day_off, ("date", "due_date")),
    "letter_changed": (letter_changed, ("supplier_name", "document_number")),
}


# --- injection ------------------------------------------------------------------------------


def _value_tokens(doc: Doc, target: str) -> list[Token]:
    """The tokens the clean extraction took the target's value from."""
    if target == "item":
        evidence = [e for e in doc.clean.line_items[0].evidence if e.role == "amount"]
    else:
        evidence = [e for e in doc.clean.fields[target].evidence if e.role == "value"]
    boxes = {e.box for e in evidence}
    return [t for t in doc.tokens if t.box in boxes]


def _swap(doc: Doc, a: str, b: str) -> list[Token] | None:
    ta, tb = _value_tokens(doc, a), _value_tokens(doc, b)
    if len(ta) != 1 or len(tb) != 1 or ta[0].text == tb[0].text:
        return None
    texts = {ta[0].id: tb[0].text, tb[0].id: ta[0].text}
    return [replace(t, text=texts.get(t.id, t.text)) for t in doc.tokens]


def _consistent(doc: Doc) -> list[Token] | None:
    """Item 1, subtotal and total raised by the same amount (and the item's unit price with it):
    every sum still holds. Only the printed tax rate can notice."""
    if not doc.clean.line_items or doc.clean.fields["subtotal"].value is None:
        return None
    item = doc.clean.line_items[0]
    qty = item.quantity or Decimal(1)
    delta = Decimal(100) * qty
    changes: dict[str, str] = {}
    for role, new in (("amount", item.amount + delta),) + (
        (("unit_price", item.unit_price + 100),) if item.unit_price is not None else ()
    ):
        boxes = {e.box for e in item.evidence if e.role == role}
        changes |= {t.id: money(new) for t in doc.tokens if t.box in boxes}
    for name in ("subtotal", "total", "amount_paid"):
        f = doc.clean.fields[name]
        if f.value is not None:
            for t in _value_tokens(doc, name):
                changes[t.id] = money(f.value + delta)
    return [replace(t, text=changes.get(t.id, t.text)) for t in doc.tokens]


def cases(doc: Doc, rng: random.Random):
    """(error, target, corrupted tokens, fields that are now wrong in the gold sense)."""
    for error, (fn, targets) in ERRORS.items():
        for target in targets:
            if target != "item" and doc.clean.fields[target].value is None:
                continue
            tokens = _value_tokens(doc, target)
            if len(tokens) != 1 and target != "supplier_name":
                continue
            if target == "supplier_name":
                tokens = tokens[:1]  # one word of the name
            new = fn(tokens[0].text, rng)
            if new is None or new == tokens[0].text:
                continue
            corrupted = [replace(t, text=new) if t.id == tokens[0].id else t for t in doc.tokens]
            yield error, target, corrupted
    for a, b in (("subtotal", "total"), ("subtotal", "tax")):
        if (corrupted := _swap(doc, a, b)) is not None:
            yield "fields_swapped", f"{a}<->{b}", corrupted
    if (corrupted := _consistent(doc)) is not None:
        yield "consistent_change", "item+subtotal+total", corrupted


def failing_rules(x) -> set[str]:
    return {r.rule for r in x.validation if r.outcome == "fail"}


def score(doc: Doc, error: str, target: str, tokens: list[Token]) -> dict:
    x = extract_fields(tokens, *doc.size, SETTINGS)
    wrong = []
    for name in GOLD_FIELDS:
        gold = doc.gold.get(name)
        value = x.fields[name].value
        o = score_field(name, None if value is None else str(value), gold)
        if not o.tp and (gold is not None or value is not None):
            wrong.append(name)
    clean_items = [i.amount for i in doc.clean.line_items]
    items_wrong = [i.amount for i in x.line_items] != clean_items
    flagged = [n for n in wrong if x.fields[n].review_reasons]
    accepted = x.decision.action == "accept"
    if not wrong and not items_wrong:
        outcome = "unaffected"
    elif accepted and any(x.fields[n].value is not None for n in wrong):
        outcome = "SILENT_WRONG"  # a wrong value accepted
    elif accepted:
        outcome = "SILENT_MISSING"  # accepted without a value the page prints
    elif flagged or (items_wrong and not wrong):
        outcome = "caught_on_field"
    else:
        outcome = "caught_elsewhere"
    return {
        "doc": doc.id,
        "error": error,
        "target": target,
        "outcome": outcome,
        "wrong_fields": wrong,
        "items_wrong": items_wrong,
        "new_failing_rules": sorted(failing_rules(x) - failing_rules(doc.clean)),
        "reasons": list(x.decision.reasons),
    }


def fully_right(doc: Doc) -> bool:
    for name in GOLD_FIELDS:
        value, gold = doc.clean.fields[name].value, doc.gold.get(name)
        if value is None and gold is None:
            continue
        if not score_field(name, None if value is None else str(value), gold).tp:
            return False
    return doc.clean.decision.action == "accept"


def main() -> None:
    docs = base_documents()
    clean_ok = [d for d in docs if fully_right(d)]
    print(f"{len(clean_ok)} of {len(docs)} documents fully right and accepted (the base)")
    rng = random.Random(14)
    rows = [score(d, e, t, toks) for d in clean_ok for e, t, toks in cases(d, rng)]
    by_error = defaultdict(Counter)
    by_target = defaultdict(Counter)
    by_rule = Counter()
    for r in rows:
        by_error[r["error"]][r["outcome"]] += 1
        by_target[r["target"]][r["outcome"]] += 1
        for rule in r["new_failing_rules"]:
            by_rule[rule] += 1
    total = Counter(r["outcome"] for r in rows)
    report = {
        "base_documents": len(clean_ok),
        "cases": len(rows),
        "outcomes": dict(total),
        "by_error": {k: dict(v) for k, v in sorted(by_error.items())},
        "by_target": {k: dict(v) for k, v in sorted(by_target.items())},
        "caught_by_rule": dict(by_rule.most_common()),
        "silent_cases": [r for r in rows if r["outcome"].startswith("SILENT")],
        "clean_false_alarms": sum(d.clean.decision.action != "accept" for d in clean_ok),
    }
    print(json.dumps({k: v for k, v in report.items() if k != "silent_cases"}, indent=1))
    print(
        "silent:", Counter((r["outcome"], r["error"], r["target"]) for r in report["silent_cases"])
    )
    OUT.mkdir(exist_ok=True)
    (OUT / f"report{('_' + sys.argv[1]) if len(sys.argv) > 1 else ''}.json").write_text(
        json.dumps({**report, "rows": rows}, indent=1)
    )


if __name__ == "__main__":
    main()
