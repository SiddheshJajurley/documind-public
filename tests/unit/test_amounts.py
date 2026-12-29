from decimal import Decimal

import pytest

from documind.normalize.amounts import parse_amount


@pytest.mark.parametrize(
    ("text", "value", "style", "currency"),
    [
        ("1,476.00", "1476.00", "international", None),
        ("1.476,00", "1476.00", "european", None),
        ("1,23,456.78", "123456.78", "indian", None),
        ("12,34,56,789.00", "123456789.00", "indian", None),
        ("12,345.67", "12345.67", "international", None),  # valid in both; reads the same
        ("12,50", "12.50", "european", None),
        ("99.50", "99.50", "plain", None),
        ("1,234,567", "1234567", "international", None),
        ("Rs. 1,800", "1800", "international", "INR"),
        ("₹1,23,456.78", "123456.78", "indian", "INR"),
        ("INR 450.00", "450.00", "plain", "INR"),
        ("1.476,00 €", "1476.00", "european", "EUR"),
        ("USD 1,234.50", "1234.50", "international", "USD"),
        ("£3.20", "3.20", "plain", "GBP"),
    ],
)
def test_formats(text: str, value: str, style: str, currency: str | None) -> None:
    parsed = parse_amount(text)
    assert parsed is not None, text
    assert (parsed.value, parsed.style, parsed.currency) == (Decimal(value), style, currency)


@pytest.mark.parametrize(
    "text", ["(12.50)", "12.50-", "-12.50", "−12.50", "12.50 CR", "-₹12.50", "₹-12.50"]
)
def test_refunds_and_credits_are_negative(text: str) -> None:
    parsed = parse_amount(text)
    assert parsed is not None and parsed.value == Decimal("-12.50") and parsed.negative


def test_dollar_sign_alone_does_not_decide_the_currency() -> None:
    parsed = parse_amount("$12.00")
    assert parsed.currency is None and "dollar_symbol_is_ambiguous" in parsed.notes


def test_one_separator_and_three_digits_is_ambiguous_unless_the_document_says_otherwise() -> None:
    assert parse_amount("1,234").ambiguous  # 1234, or 1.234 in a decimal-comma locale?
    assert parse_amount("1,234", decimal_hint=".").value == Decimal("1234")
    assert parse_amount("1,234", decimal_hint=",").value == Decimal("1.234")


def test_a_missing_decimal_point_is_flagged_not_fixed() -> None:
    parsed = parse_amount("9950")  # was it 99.50? Only context can say.
    assert parsed.value == Decimal("9950") and "no_decimal_separator" in parsed.notes


@pytest.mark.parametrize(
    "text",
    [
        "",
        "abc",
        "1,476.0O",
        "l,476.00",
        "14,76.00",
        "1,47600",
        "1,2,3",
        "12.",
        "INV-2026",
        "1.234.5,67",
        "1,23,4",
        "2, 30",  # E05: these raised InvalidOperation instead of returning None
        "4, 4",
        "6. 89",
    ],
)
def test_malformed_or_ocr_damaged_text_is_not_an_amount(text: str) -> None:
    assert parse_amount(text) is None
