"""ADR-0075: an automatic accept passes the same checks as a person's approval."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from documind.extraction.extract import Decision, ExtractionSettings
from documind.pipeline.finalize import check_accept, finalize
from documind.pipeline.process import process_all
from documind.suppliers import InMemorySuppliers
from documind.synth.invoice import make_invoice
from documind.synth.notes import make_delivery_note


@pytest.fixture(scope="module")
def accepted():
    settings = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    (result,) = process_all(make_invoice(3000).pdf, settings, None, verify_text_layer=False)
    assert result.extraction.decision.action == "accept"
    return result


def with_field(result, name, value):
    x = result.extraction
    fields = x.fields | {name: replace(x.fields[name], value=value)}
    return replace(result, extraction=replace(x, fields=fields))


def test_a_sound_accept_is_returned_unchanged(accepted) -> None:
    assert check_accept(accepted) is accepted
    assert finalize([accepted])[0].extraction.decision == Decision("accept", ())


def test_an_accept_whose_total_does_not_add_up_goes_to_a_person(accepted) -> None:
    total = accepted.extraction.fields["total"].value
    wrong = with_field(accepted, "total", total + Decimal("100"))
    assert wrong.extraction.decision.action == "accept"
    decision = check_accept(wrong).extraction.decision
    assert decision.action == "human_review"
    assert "approval_check:rule_failed:R-ARITH-002" in decision.reasons


def test_an_accept_with_a_required_value_missing_goes_to_a_person(accepted) -> None:
    decision = check_accept(with_field(accepted, "document_number", None)).extraction.decision
    assert decision.action == "human_review"
    assert "approval_check:required_field_missing:document_number" in decision.reasons


@pytest.mark.parametrize("action", ["human_review", "retake_photo"])
def test_other_decisions_are_not_touched(accepted, action) -> None:
    x = replace(accepted.extraction, decision=Decision(action, ("blurry",)))
    other = replace(accepted, extraction=x)
    assert check_accept(other) is other


def test_the_check_runs_after_the_supplier_memory(accepted) -> None:
    x = accepted.extraction
    memory = InMemorySuppliers()
    memory.confirm(
        x.fields["supplier_name"].value, x.fields["document_number"].value, x.document_type.kind
    )
    (after,) = finalize([accepted], memory)
    assert after.extraction.decision.action == "human_review"  # a duplicate: memory's reason
    assert not any(r.startswith("approval_check") for r in after.extraction.decision.reasons)


def test_a_delivery_note_prints_no_amounts_and_stays_accepted() -> None:
    """Every row of a delivery note was a critical "no readable amount": a person could not
    approve one without explaining each row, and no accept would have passed the check."""
    settings = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    pdf = make_delivery_note(46000).pdf
    (note,) = process_all(pdf, settings, None, verify_text_layer=False)
    x = note.extraction
    assert x.document_type.kind == "delivery_note" and x.line_items
    assert all(i.amount is None for i in x.line_items)
    assert x.decision.action == "accept"
    assert check_accept(note) is note


def test_a_priced_row_without_its_amount_still_counts_on_a_delivery_note() -> None:
    settings = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    (note,) = process_all(make_delivery_note(46000).pdf, settings, None, verify_text_layer=False)
    first, *rest = note.extraction.line_items
    items = (replace(first, unit_price=Decimal("2.50")), *rest)
    priced = replace(note, extraction=replace(note.extraction, line_items=items))
    reasons = check_accept(priced).extraction.decision.reasons
    assert len(reasons) == 1 and "item_amount_missing" in reasons[0]
