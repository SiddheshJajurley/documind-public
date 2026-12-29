"""The discrepancy engine and effective line items (ADR-0072, stage S1).

The fixture is the stored result of photo-7343, a synthetic phone receipt from our own generator
(`synth/receipt.py`; not WildReceipt). It is the Garden-gloves case: the row was stored as 370,
the amount cell re-read as 5.70 in 4 of 6 reads, and approval was not blocked. It also has a row
where the majority of the re-reads is wrong (Paper towels: 29.12 in 4 reads, 2 x 14.86 = 29.72).
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from documind.verification.discrepancies import CRITICAL, verify
from documind.verification.items import effective_items, rule_rows

FIXTURE = Path(__file__).parents[1] / "fixtures" / "verification" / "photo-7343.result.json"
TODAY = dt.date(2026, 11, 15)
# The row values that make the 15 rows add up to the confirmed subtotal 274.64.
CONSISTENT = {
    "m4": "5.70",
    "m6": "7.53",
    "m11": "55.59",
    "m15": "12.72",
    "m16": "35.79",
    "m19": "29.72",
}


@pytest.fixture
def result() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def by_id(v) -> dict[str, dict]:
    return {d["id"]: d for d in v.discrepancies}


def corrected(values: dict[str, str]) -> dict:
    return {
        "rows": {
            row: {"reviewed": {"amount": {"value": amount, "state": "corrected", "by": "t"}}}
            for row, amount in values.items()
        }
    }


# ---------------------------------------------------------------- the Garden-gloves case


def test_garden_gloves_is_a_critical_lost_decimal_with_the_reread_as_a_candidate(result) -> None:
    d = by_id(verify(result, today=TODAY))["item:m4:amount:lost_decimal"]
    assert d["severity"] == CRITICAL and d["status"] == "open"
    assert d["also"] == ["reread_disagrees"]
    assert d["value"] == d["machine_value"] == "370"  # the machine value is kept, not replaced
    first = d["candidates"][0]
    assert first["value"] == "5.70"
    assert {"source": "reread_vote", "detail": "4 of 6 reads", "reads": 4} in first["supports"]
    assert all(c["value"] != "370" for c in d["candidates"])


def test_a_candidate_carries_only_its_value_and_where_it_came_from(result) -> None:
    """No probability, no "verified" flag: a candidate is a value and its supports."""
    sources = {"reread_vote", "reread_reading", "reread_digits", "qty_x_unit_price", "sum"}
    sources |= {"date_other_order", "arithmetic", "reading", "decimal_inserted"}
    for d in verify(result, today=TODAY).discrepancies:
        for c in d["candidates"]:
            assert set(c) == {"value", "supports"}
            for s in c["supports"]:
                assert s["source"] in sources and set(s) <= {"source", "detail", "reads"}
            assert "verified" not in json.dumps(c).lower()


def test_the_garden_gloves_signals_stay_separate(result) -> None:
    signals = by_id(verify(result, today=TODAY))["item:m4:amount:lost_decimal"]["signals"]
    assert signals["ocr_agreement"] == 0.75 and signals["read_by"] == "majority"
    assert signals["confidence"] is None  # items have no calibrated confidence; none invented
    assert {"rule": "R-ARITH-001", "outcome": "unable_to_evaluate"} in signals["rules"]
    assert signals["row_notes"] == ["amount_no_decimal_point"]


def test_the_garden_gloves_evidence_box_and_crop_point_at_the_amount(result) -> None:
    d = by_id(verify(result, today=TODAY))["item:m4:amount:lost_decimal"]
    assert [e["text"] for e in d["evidence"]] == ["370"]
    box, crop = d["evidence"][0]["bbox"], d["crop"]
    assert crop["x0"] < box["x0"] < box["x1"] < crop["x1"]
    assert crop["y0"] < box["y0"] < box["y1"] < crop["y1"]


def test_unreadable_rows_under_a_confirmed_subtotal_are_critical(result) -> None:
    """The gap that let the receipt through: R-ARITH-001 could not be checked, and that counted
    as nothing wrong."""
    d = by_id(verify(result, today=TODAY))["document:line_items:sum:items_unbalanced"]
    assert d["severity"] == CRITICAL
    assert d["signals"]["target_confirmed"] is True
    assert "4 of 15 rows have no amount" in d["message"]


def test_the_sum_finds_one_consistent_assignment_and_the_majority_is_wrong_once(result) -> None:
    v = verify(result, today=TODAY)
    found = by_id(v)
    search = found["document:line_items:sum:items_unbalanced"]["sum_search"]
    assert search["outcome"] == "unique"
    assert {a["row"]: a["value"] for a in search["assignment"]} == CONSISTENT
    towels = {c["value"]: c for c in found["item:m19:amount:item_amount_missing"]["candidates"]}
    sources = {v: {s["source"] for s in c["supports"]} for v, c in towels.items()}
    assert sources["29.12"] == {"reread_vote"}  # 4 of 6 reads, and wrong
    assert sources["29.72"] == {"reread_reading", "qty_x_unit_price", "sum"}
    assert found["item:m19:amount:item_amount_missing"]["candidates"][0]["value"] == "29.72"


def test_decimal_less_reads_of_another_length_are_not_candidates(result) -> None:
    found = by_id(verify(result, today=TODAY))
    bulb = [c["value"] for c in found["item:m11:amount:item_amount_missing"]["candidates"]]
    assert "993.09" not in bulb  # "99309" beside "55.59": a different misreading
    gloves = [c["value"] for c in found["item:m4:amount:lost_decimal"]["candidates"]]
    assert "5.79" in gloves  # "579" beside "5.70": the same digits count, point lost


def test_the_date_offers_the_other_order_only_when_it_is_possible(result) -> None:
    d = by_id(verify(result, today=TODAY))["field:date:value:date_out_of_range"]
    assert [c["value"] for c in d["candidates"]] == ["2026-11-12"]
    early = by_id(verify(result, today=dt.date(2026, 10, 27)))
    assert early["field:date:value:date_out_of_range"]["candidates"] == []


# ---------------------------------------------------------------- resolving


def test_correcting_the_row_closes_its_discrepancy_and_keeps_the_machine_value(result) -> None:
    v = verify(result, reviewed_items=corrected({"m4": "5.70"}), today=TODAY)
    assert not [d for d in v.discrepancies if d["target"].get("row") == "m4"]
    row = next(r for r in v.items if r["row"] == "m4")
    assert row["amount"] == "5.70" and row["machine"]["amount"] == "370"


def test_correcting_every_flagged_row_balances_the_items(result) -> None:
    reviewed = {"date": {"value": "2026-11-12", "state": "corrected"}}
    v = verify(result, reviewed, corrected(CONSISTENT), today=TODAY)
    assert v.discrepancies == []
    assert next(c for c in v.checks if c["rule"] == "R-ARITH-001")["outcome"] == "pass"
    assert v.counts == {s: {"open": 0, "total": 0} for s in ("critical", "warning", "info")}


def test_a_wrong_correction_is_still_caught_by_the_arithmetic(result) -> None:
    rows = dict(CONSISTENT, m4="5.79")
    found = by_id(verify(result, reviewed_items=corrected(rows), today=TODAY))
    assert "item:m4:amount:lost_decimal" not in found  # a person's value is not a misreading
    unbalanced = found["document:line_items:sum:items_unbalanced"]
    assert unbalanced["message"] == "15 line items sum to 274.73, subtotal says 274.64"


def test_keeping_the_value_resolves_it_only_for_that_value(result) -> None:
    did = "item:m4:amount:lost_decimal"
    kept = {did: {"basis": "amount=370", "kind": "value_is_correct", "by": "t", "note": "seen"}}
    v = verify(result, resolved=kept, today=TODAY)
    assert by_id(v)[did]["status"] == "resolved"
    assert by_id(v)[did]["resolution"]["note"] == "seen"
    assert did not in {d["id"] for d in v.open_critical}
    stale = {did: dict(kept[did], basis="amount=371")}
    assert by_id(verify(result, resolved=stale, today=TODAY))[did]["status"] == "open"


def test_removing_an_unreadable_row_removes_its_discrepancy(result) -> None:
    items = {"rows": {"m6": {"removed": True, "note": "duplicate", "by": "t"}}}
    found = by_id(verify(result, reviewed_items=items, today=TODAY))
    assert "item:m6:amount:item_amount_missing" not in found


# ---------------------------------------------------------------- the other critical kinds


def test_a_total_that_does_not_follow_is_critical_with_the_arithmetic_candidate(result) -> None:
    reviewed = {"total": {"value": "275.64", "state": "corrected"}}
    d = by_id(verify(result, reviewed, today=TODAY))["field:total:value:total_mismatch"]
    assert d["value"] == "275.64" and d["machine_value"] == "274.64"
    assert [c["value"] for c in d["candidates"]] == ["274.64"]


def test_a_money_field_without_its_decimal_point(result) -> None:
    result["fields"]["tax"].update(value="1308", raw_text="1308")
    d = by_id(verify(result, today=TODAY))["field:tax:value:lost_decimal"]
    assert [c["value"] for c in d["candidates"]] == ["13.08"]
    assert d["signals"]["confidence"] == result["fields"]["tax"]["confidence"]


def test_a_conflicting_required_field_is_critical(result) -> None:
    f = result["fields"]["document_number"]
    f.update(
        status="conflict",
        value=None,
        candidates=[
            {"value": "0071-157", "raw_text": "0071-157"},
            {"value": "0071-151", "raw_text": "0071-151"},
        ],
    )
    d = by_id(verify(result, today=TODAY))["field:document_number:value:field_conflict"]
    assert [c["value"] for c in d["candidates"]] == ["0071-157", "0071-151"]


def test_a_row_whose_quantity_times_price_disagrees(result) -> None:
    rows = dict(CONSISTENT)
    del rows["m16"]
    items = corrected(rows)
    items["rows"]["m7"] = {"reviewed": {"amount": {"value": "17.65", "state": "corrected"}}}
    found = by_id(verify(result, reviewed_items=items, today=TODAY))
    d = found["item:m7:amount:qty_price_mismatch"]
    assert d["message"] == "2 x 8.82 = 17.64, but the amount is 17.65"
    assert [c["value"] for c in d["candidates"]] == ["17.64"]


def test_a_result_without_items_or_reread_has_no_item_discrepancies(result) -> None:
    result["line_items"], result["item_reread"] = [], None
    ids = {d["id"] for d in verify(result, today=TODAY).discrepancies}
    assert ids == {"field:date:value:date_out_of_range"}


def test_the_engine_never_writes_into_what_it_reads(result) -> None:
    before = copy.deepcopy(result)
    verify(result, {}, corrected({"m4": "5.70"}), {}, today=TODAY)
    assert result == before


# ---------------------------------------------------------------- effective rows


def test_added_rows_follow_their_anchor_in_the_order_they_were_added(result) -> None:
    items = {
        "rows": {
            "a2": {
                "added": True,
                "after": "m4",
                "reviewed": {"description": {"value": "B"}, "amount": {"value": "1.00"}},
            },
            "a1": {
                "added": True,
                "after": "m4",
                "reviewed": {"description": {"value": "A"}, "amount": {"value": "2.00"}},
            },
            "a3": {
                "added": True,
                "after": None,
                "reviewed": {"description": {"value": "C"}, "amount": {"value": "3.00"}},
            },
        }
    }
    order = [r["row"] for r in effective_items(result, items)]
    assert order[:4] == ["a3", "m4", "a1", "a2"]


def test_removed_rows_are_listed_but_not_checked(result) -> None:
    rows = effective_items(result, {"rows": {"m5": {"removed": True}}})
    assert next(r for r in rows if r["row"] == "m5")["removed"] is True
    assert 5 not in {r["line"] for r in rule_rows(rows)}


def test_confirming_a_doubted_reading_does_not_clear_the_doubt(result) -> None:
    """Regression (UI review of the contract): a confirmation without a reason must not make a
    critical discrepancy disappear; only a correction or a resolution with a reason does."""
    confirmed = {"rows": {"m4": {"reviewed": {"amount": {"value": "370", "state": "confirmed"}}}}}
    found = by_id(verify(result, reviewed_items=confirmed, today=TODAY))
    assert found["item:m4:amount:lost_decimal"]["status"] == "open"
    reviewed = {"date": {"value": "2026-12-11", "state": "confirmed"}}
    found = by_id(verify(result, reviewed, today=TODAY))
    assert found["field:date:value:date_out_of_range"]["candidates"][0]["value"] == "2026-11-12"


def test_counts_give_open_and_total_per_severity(result) -> None:
    did = "item:m4:amount:lost_decimal"
    kept = {did: {"basis": "amount=370", "kind": "value_is_correct", "note": "seen"}}
    counts = verify(result, resolved=kept, today=TODAY).counts
    assert counts["critical"] == {"open": 7, "total": 8}
    assert counts["warning"] == counts["info"] == {"open": 0, "total": 0}


def test_an_item_edit_is_attributed_like_a_field_edit(result) -> None:
    record = {"value": "5.70", "state": "corrected", "by": "anna", "at": "t", "note": "n"}
    rows = effective_items(result, {"rows": {"m4": {"reviewed": {"amount": record}}}})
    m4 = next(r for r in rows if r["row"] == "m4")
    assert m4["reviewed"] == {"amount": record} and m4["line"] == 4


# ---------------------------------------------------------------- item edits (S2)


def test_a_computed_amount_follows_the_quantity_until_a_person_types_it(result) -> None:
    from documind.verification.edits import add_row, edit_row

    state, row, _ = add_row(result, {}, "m23", {"description": "Bag", "quantity": "2",
                                                "unit_price": "0.05"}, "R", "t", None)  # fmt: skip
    state, events = edit_row(result, state, row, {"quantity": "3"}, [], None, "R", "t", None)
    amount = next(r for r in effective_items(result, state) if r["row"] == row)["amount"]
    assert amount == "0.15" and [e.field for e in events][-1] == f"line_items[{row}].amount"
    state, _ = edit_row(result, state, row, {"amount": "0.20"}, [], None, "R", "t", None)
    state, _ = edit_row(result, state, row, {"quantity": "5"}, [], None, "R", "t", None)
    final = next(r for r in effective_items(result, state) if r["row"] == row)
    assert final["amount"] == "0.20" and final["computed"] == []  # typed, so kept


def test_only_a_discount_row_takes_a_negative_amount(result) -> None:
    from documind.review import ReviewError
    from documind.verification.edits import add_row

    state, row, _ = add_row(result, {}, None, {"description": "Coupon discount",
                                               "amount": "-1.50"}, "R", "t", None)  # fmt: skip
    assert next(r for r in effective_items(result, state) if r["row"] == row)["amount"] == "-1.50"
    with pytest.raises(ReviewError, match="discount"):
        add_row(result, {}, None, {"description": "Bread", "amount": "-1.50"}, "R", "t", None)


def test_item_values_are_stored_in_canonical_form() -> None:
    from documind.verification.edits import parse_item_value

    assert parse_item_value("amount", "5.7") == "5.70"
    assert parse_item_value("quantity", "0.745") == "0.745"
    assert parse_item_value("quantity", "2.0") == "2"
    assert parse_item_value("tax_rate", "7.50") == "7.5"
    assert parse_item_value("amount", "") is None
