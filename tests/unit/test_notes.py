"""Credit notes and delivery notes as types of their own (Stage 6.2, ADR-0039): routing, their
fields and rules, the schemas' contracts, review editing, and that invoices read as before."""

import copy
import datetime as dt
from decimal import Decimal

import pytest
from jsonschema import Draft202012Validator

from documind import review
from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings
from documind.extraction.labels import find_labels
from documind.extraction.model import Field, LineItem, Status
from documind.extraction.tokens import Token, group_lines
from documind.pipeline.process import process_bytes
from documind.schemas import build
from documind.synth.notes import CREDIT_STYLES, make_credit_note, make_delivery_note
from documind.synth.other_documents import make_other
from documind.validation.rules import validate

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
TODAY = dt.date(2026, 12, 31)


def output(pdf: bytes) -> dict:
    return process_bytes(pdf, SETTINGS, None).to_dict("file.pdf")


def errors(out: dict) -> list[str]:
    validator = Draft202012Validator(build(out["schema_id"]))
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(out)]


def values(out: dict) -> dict:
    return {k: f["value"] for k, f in out["fields"].items()}


@pytest.mark.parametrize("style", CREDIT_STYLES)
def test_a_credit_note_is_read_as_a_positive_credit_and_accepted(style) -> None:
    note = make_credit_note(10 + CREDIT_STYLES.index(style), style)
    out = output(note.pdf)
    assert out["schema_id"] == "credit_note/1.2.0"
    assert out["document_type"]["kind"] == "credit_note"
    assert out["decision"]["action"] == "accept", out["decision"]["reasons"]
    got = values(out)
    assert {k: got[k] for k in note.gold} == note.gold
    negative = "printed_negative" in out["fields"]["total"]["notes"]
    assert negative == (style in ("minus", "parens"))
    assert out["line_items_status"] == "verified"
    assert errors(out) == []


def test_a_credit_note_without_the_original_invoice_goes_to_review() -> None:
    out = output(make_other(4000, "credit_note"))  # an invoice retitled: no original invoice
    assert out["document_type"]["kind"] == "credit_note"
    assert out["decision"]["action"] == "human_review"
    assert "original_invoice_number:required_field_missing" in out["decision"]["reasons"]
    assert errors(out) == []


def _fields(**v) -> dict[str, Field]:
    names = (
        "supplier_name document_number date due_date currency subtotal tax total amount_paid "
        "original_invoice_number order_reference delivery_address total_quantity"
    ).split()
    return {
        n: Field(n, v.get(n), Status.EXTRACTED if v.get(n) is not None else Status.MISSING)
        for n in names
    }


def _rule(results, name):
    return next(r for r in results if r.rule == name)


def test_r_crn_001_the_original_invoice_must_not_be_the_credit_notes_own_number() -> None:
    base = dict(total=Decimal("10.00"), date=dt.date(2026, 1, 2), document_number="CN-1")
    ok = validate(_fields(**base, original_invoice_number="INV-7"), [], TODAY, kind="credit_note")
    same = validate(_fields(**base, original_invoice_number="CN-1"), [], TODAY, kind="credit_note")
    word = validate(_fields(**base, original_invoice_number="see"), [], TODAY, kind="credit_note")
    assert _rule(ok, "R-CRN-001").outcome == "pass"
    assert _rule(same, "R-CRN-001").outcome == "fail"
    assert _rule(word, "R-CRN-001").outcome == "fail"
    assert not any(r.rule == "R-CRN-001" for r in validate(_fields(**base), [], TODAY))


def test_r_qty_rules_whole_positive_quantities_that_add_up() -> None:
    def items(*qs):
        return [LineItem(k, f"item {k}", None, q) for k, q in enumerate(qs)]

    def check(qs, total):
        f = _fields(total_quantity=total)
        return validate(f, items(*qs), TODAY, required=(), kind="delivery_note")

    good = check((Decimal(3), Decimal(1200)), Decimal(1203))
    assert {r.rule: r.outcome for r in good if r.rule.startswith("R-QTY")} == {
        "R-QTY-001": "pass",
        "R-QTY-002": "pass",
    }
    assert _rule(check((Decimal(3), Decimal(4)), Decimal(8)), "R-QTY-002").outcome == "fail"
    assert _rule(check((Decimal("2.5"),), None), "R-QTY-001").outcome == "fail"
    assert _rule(check((None, Decimal(1)), Decimal(1)), "R-QTY-001").outcome == "fail"
    assert _rule(check((Decimal(1),), None), "R-QTY-002").outcome == "unable_to_evaluate"


def test_a_delivery_note_with_a_total_quantity_is_accepted_with_every_quantity() -> None:
    note = make_delivery_note(1, with_total=True)
    out = output(note.pdf)
    assert out["schema_id"] == "delivery_note/1.2.0"
    assert out["decision"]["action"] == "accept", out["decision"]["reasons"]
    got = values(out)
    assert {k: got[k] for k in note.gold} == note.gold
    quantities = [int(Decimal(i["quantity"])) for i in out["line_items"]]
    assert quantities == list(note.quantities)
    assert all(i["amount"] is None for i in out["line_items"])
    assert out["line_items_status"] == "verified"
    assert errors(out) == []


def test_a_delivery_note_without_a_total_quantity_goes_to_review() -> None:
    out = output(make_delivery_note(3, with_total=False).pdf)
    assert out["decision"]["action"] == "human_review"
    assert out["decision"]["reasons"] == ["line_items_unverified"]
    assert errors(out) == []


def test_the_delivery_note_contract_needs_items_with_quantities() -> None:
    out = output(make_delivery_note(1, with_total=True).pdf)
    no_items = copy.deepcopy(out) | {"line_items": []}
    assert errors(no_items)
    no_quantity = copy.deepcopy(out)
    no_quantity["line_items"][0]["quantity"] = None
    assert errors(no_quantity)


def _line(text: str) -> list:
    tokens, x = [], 0.0
    for k, word in enumerate(text.split()):
        tokens.append(Token(f"t{k}", word, BBox(x, 0, x + 10 * len(word), 12), 1.0, "text_layer"))
        x += 10 * len(word) + 6
    return group_lines(tokens)


def test_type_labels_are_read_only_on_their_type() -> None:
    [line] = _line("Delivery No: D-1 Total qty 7 Order no 55")
    on_invoice = [(m.field, m.phrase) for m in find_labels(line, frozenset({"total", "date"}))]
    assert on_invoice == []  # nothing claimed; "Total qty" is not "total"
    note = frozenset({"delivery_note_number", "total_quantity", "order_reference"})
    assert [(m.field, m.phrase) for m in find_labels(line, note)] == [
        ("document_number", "delivery no"),
        ("total_quantity", "total qty"),
        ("order_reference", "order no"),
    ]


def test_review_edits_and_rechecks_a_delivery_note() -> None:
    out = output(make_delivery_note(1, with_total=True).pdf)
    assert review.parse_value("total_quantity", " 0012 ") == "12"
    with pytest.raises(review.ReviewError):
        review.parse_value("total_quantity", "12.5")
    vals = review.effective(out, {})
    assert review.approval_blockers(vals, review.recheck(out, vals, TODAY), [], ("date",)) == []
    vals["total_quantity"] = "1"
    checks = review.recheck(out, vals, TODAY)
    assert any(c["rule"] == "R-QTY-002" and c["outcome"] == "fail" for c in checks)
    assert review.required_for(out) == ("date", "document_number")
