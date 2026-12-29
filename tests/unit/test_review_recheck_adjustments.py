"""Remediation R-05 (audit F-04): a review re-checks R-ARITH-002 exactly as the extraction did,
with the service charges and discounts printed on the page and the deployment's tolerance.

Before, the adjustments were used at extraction but not stored, and the review re-check passed
none: a total the machine correctly flagged (OCR read 100.00 where the page says 110.00 after a
10.00 service charge) passed in review and could be approved with nothing blocking it; a
correct total with a printed discount failed in review and forced an override."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import jsonschema
import pytest

from documind import review as rv
from documind import schemas
from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.serialize import extraction_to_dict
from documind.extraction.tokens import Token

TODAY = dt.date(2026, 12, 31)
SETTINGS = ExtractionSettings(date_order="DMY", today=TODAY)


def page(adjustment: tuple[str, str] | None, total: str) -> list[Token]:
    lines = [
        [(20, "INVOICE")],
        [(20, "Invoice No: INV-2026-1001"), (400, "Date: 14/10/2026")],
        [(20, "Subtotal"), (600, "100.00")],
        *([[(20, adjustment[0]), (600, adjustment[1])]] if adjustment else []),
        [(20, "Total"), (600, total)],
    ]
    tokens, n = [], 0
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                tokens.append(
                    Token(f"t{n}", word, BBox(x, y, x + width, y + 22), 1.0, "text_layer")
                )
                n += 1
                x += width + 10
    return tokens


def outcomes(result: dict) -> tuple[str, str]:
    machine = next(v for v in result["validation"] if v["rule"] == "R-ARITH-002")["outcome"]
    checks = rv.recheck(result, rv.effective(result, {}), TODAY, None)
    return machine, next(c for c in checks if c["rule"] == "R-ARITH-002")["outcome"]


def output(adjustment, total, settings=SETTINGS) -> dict:
    return extraction_to_dict(extract_fields(page(adjustment, total), 800, 1200, settings))


def test_a_total_misread_under_a_service_charge_fails_in_review_too() -> None:
    result = output(("Service Charge", "10.00"), "100.00")  # the page says 110.00
    assert result["adjustments"] == [{"label": "service charge", "amount": "10.00"}]
    assert outcomes(result) == ("fail", "fail")


@pytest.mark.parametrize(
    ("adjustment", "total"),
    [(("Service Charge", "10.00"), "110.00"), (("Discount", "10.00"), "90.00")],
)
def test_a_correct_total_with_an_adjustment_passes_in_review_too(adjustment, total) -> None:
    assert outcomes(output(adjustment, total)) == ("pass", "pass")


def test_a_page_without_adjustments_has_no_new_key() -> None:
    result = output(None, "100.00")
    assert "adjustments" not in result
    assert outcomes(result) == ("pass", "pass")


def test_a_result_stored_before_the_adjustments_key_is_rechecked_as_before() -> None:
    result = output(("Service Charge", "10.00"), "110.00")
    del result["adjustments"]  # as stored by schema 1.2.0
    assert outcomes(result)[1] == "fail"  # the old behaviour: unchanged for old results


def test_review_uses_the_deployments_tolerance() -> None:
    lenient = replace(SETTINGS, tolerance=Decimal("0.01"))
    result = output(None, "100.01", lenient)
    assert result["settings"]["tolerance"] == "0.01"
    assert outcomes(result) == ("pass", "pass")


def test_the_output_with_adjustments_matches_its_schema() -> None:
    """The key is declared (optional) in 1.3.0; whole outputs are validated by the contract tests
    in test_schemas.py, which use full process results."""
    result = output(("Service Charge", "10.00"), "110.00")
    assert result["schema_id"] == "invoice/1.3.0"
    schema = schemas.build(result["schema_id"])
    assert "adjustments" not in schema["required"]
    jsonschema.validate(result["adjustments"], schema["properties"]["adjustments"])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate([{"label": "x", "amount": 10.0}], schema["properties"]["adjustments"])
