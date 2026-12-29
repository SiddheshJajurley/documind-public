"""ADR-0064: the check of OCR'd identifiers, and the supplier memory."""

import pytest

from documind.domain.geometry import BBox
from documind.extraction import identifiers
from documind.extraction.doctype import DocumentType
from documind.extraction.extract import Decision, Extraction, ExtractionSettings, extract_fields
from documind.extraction.identifiers import (
    CHECKED,
    UNCHECKED,
    check_identifiers,
    identifier_shaped,
    readers_agree,
)
from documind.extraction.model import Evidence, Field, Status
from documind.extraction.tokens import Token
from documind.suppliers import (
    DUPLICATE,
    KNOWN,
    SHAPE,
    InMemorySuppliers,
    apply_memory,
    number_shape,
    supplier_key,
)

BOX = BBox(0, 0, 10, 10)


def ev(text: str, agreement: float = 1.0, engine: str = "agree", method: str = "unanimous"):
    return Evidence("value", text, BOX, agreement, method, agreement, engine)


def field(name, value, *evidence, reasons=(), status=Status.EXTRACTED) -> Field:
    return Field(name, value, status, value, tuple(evidence), review_reasons=tuple(reasons))


# --- the number check ------------------------------------------------------------------------


def test_two_readers_must_agree_exactly_on_every_word() -> None:
    assert readers_agree([ev("INV-2026-5857")])
    assert not readers_agree([ev("INV-2026-58457", engine="disagree")])  # ADR-0026's case
    assert not readers_agree([ev("INV-2026-5857", agreement=0.96)])  # a Tesseract view differs
    assert not readers_agree([ev("INV-2026-5857", engine="missed")])
    assert not readers_agree([ev("INV-2026-5857", engine="")])  # no second engine
    assert not readers_agree([ev("No."), ev("5857", engine="disagree")])
    assert not readers_agree([])


@pytest.mark.parametrize(
    ("value", "shaped"),
    [
        ("INV-2026-5857", True),
        ("5293-673", True),
        ("INV/24-52/636", True),
        ("12345", True),  # a plain run of digits is a fine number
        ("90.31", False),  # an amount (bench data: taken as the number)
        ("1,200.00", False),
        ("14/10/2026", False),  # a date
        ("INVOICE", False),  # no digit
        ("", False),
        (None, False),
    ],
)
def test_an_identifier_has_a_digit_and_is_no_amount_or_date(value, shaped) -> None:
    assert identifier_shaped(value) is shaped


def numbers(*evidence, value="INV-2026-5857"):
    return {"document_number": field("document_number", value, *evidence, reasons=(UNCHECKED,))}


def test_the_check_lifts_the_rule_only_in_a_proven_domain() -> None:
    proven = frozenset({"invoice_ocr"})
    lifted = check_identifiers(numbers(ev("INV-2026-5857")), "invoice_ocr", proven)
    assert lifted["document_number"].review_reasons == ()
    assert CHECKED in lifted["document_number"].notes
    kept = check_identifiers(numbers(ev("INV-2026-5857")), "receipt_ocr", proven)
    assert kept["document_number"].review_reasons == (UNCHECKED,)


def test_the_check_keeps_the_rule_when_the_readers_differ_or_it_is_an_amount() -> None:
    proven = frozenset({"invoice_ocr"})
    differ = check_identifiers(
        numbers(ev("INV-2026-58457", engine="disagree")), "invoice_ocr", proven
    )
    assert differ["document_number"].review_reasons == (UNCHECKED,)
    amount = check_identifiers(numbers(ev("90.31"), value="90.31"), "invoice_ocr", proven)
    assert amount["document_number"].review_reasons == (UNCHECKED,)


def test_without_the_learned_file_nothing_is_proven(tmp_path) -> None:
    assert identifiers.proven_domains(tmp_path / "absent.json") == frozenset()
    path = tmp_path / "check.json"
    path.write_text(
        '{"domains": {"invoice_ocr": {"proven": true}, "receipt_ocr": {"proven": false}}}'
    )
    assert identifiers.proven_domains(path) == frozenset({"invoice_ocr"})


def invoice_page(engine: str) -> list[Token]:
    lines = [
        [(20, "INVOICE")],
        [(20, "Invoice No: INV-2026-5857"), (400, "Date: 14/10/2026")],
        [(20, "Subtotal"), (600, "1,200.00")],
        [(20, "VAT 23%"), (600, "276.00")],
        [(20, "Total"), (600, "1,476.00")],
    ]
    tokens, n = [], 0
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                tokens.append(
                    Token(
                        f"t{n}",
                        word,
                        BBox(x, y, x + width, y + 22),
                        1.0,
                        "unanimous",
                        engine=engine,
                    )  # fmt: skip
                )
                n += 1
                x += width + 10
    return tokens


def test_extraction_applies_the_check_when_the_domain_is_proven(monkeypatch) -> None:
    import datetime as dt

    settings = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
    monkeypatch.setattr(identifiers, "proven_domains", lambda: frozenset({"invoice_ocr"}))
    agreed = extract_fields(invoice_page("agree"), 800, 1200, settings).fields["document_number"]
    assert agreed.value == "INV-2026-5857"
    assert UNCHECKED not in agreed.review_reasons and CHECKED in agreed.notes
    differ = extract_fields(invoice_page("disagree"), 800, 1200, settings).fields["document_number"]
    assert UNCHECKED in differ.review_reasons
    monkeypatch.setattr(identifiers, "proven_domains", lambda: frozenset())
    unproven = extract_fields(invoice_page("agree"), 800, 1200, settings).fields["document_number"]
    assert UNCHECKED in unproven.review_reasons


# --- supplier memory -------------------------------------------------------------------------


def test_supplier_names_match_whatever_their_case_spacing_and_punctuation() -> None:
    assert supplier_key("Morton-Leach, Ltd.") == supplier_key("MORTON  LEACH LTD")
    assert supplier_key("Rhonda Cruz") != supplier_key("Morton-Leach")
    assert supplier_key("  ") is None and supplier_key(None) is None
    assert number_shape("INV-2026-5857") == "AAA-9999-9999"


def extraction(supplier: Field, number: Field, action=None, reasons=None, kind=None) -> Extraction:
    fields = {"supplier_name": supplier, "document_number": number}
    if reasons is None:
        reasons = tuple(f"{n}:{r}" for n, f in fields.items() for r in f.review_reasons)
    action = action or ("human_review" if reasons else "accept")
    doctype = DocumentType(kind, 0, 0, ()) if kind else None
    return Extraction(
        (800, 1200), fields, [], [], Decision(action, tuple(reasons)), document_type=doctype
    )


def checked_number(value="INV-2026-5857"):
    return field("document_number", value, ev(value))


def memory_with(*pairs) -> InMemorySuppliers:
    memory = InMemorySuppliers()
    for supplier, number in pairs:
        memory.confirm(supplier, number)
    return memory


def test_a_known_supplier_read_by_both_readers_is_confirmed_and_the_document_accepted() -> None:
    supplier = field("supplier_name", "Morton-Leach", ev("Morton-Leach"),
                     reasons=("low_field_confidence",))  # fmt: skip
    x = apply_memory(extraction(supplier, checked_number()), memory_with(("MORTON LEACH", "A-1")))
    assert x.fields["supplier_name"].review_reasons == ()
    assert KNOWN in x.fields["supplier_name"].confirmed_by
    assert x.decision == Decision("accept", ())


def test_an_unknown_name_or_a_reader_disagreement_stays_in_review() -> None:
    memory = memory_with(("Morton-Leach", "A-1"))
    wrong_line = field("supplier_name", "Rhonda Cruz", ev("Rhonda Cruz"),
                       reasons=("low_field_confidence",))  # fmt: skip
    x = apply_memory(extraction(wrong_line, checked_number()), memory)
    assert x.decision.reasons == ("supplier_name:low_field_confidence",)
    misread = field("supplier_name", "Morton-Leach", ev("Morton-Leach", engine="disagree"),
                    reasons=("uncertain_ocr",))  # fmt: skip
    x = apply_memory(extraction(misread, checked_number()), memory)
    assert x.decision.action == "human_review"
    assert apply_memory(extraction(wrong_line, checked_number()), None).decision.action == (
        "human_review"
    )


def test_other_reasons_stay_when_the_supplier_is_known() -> None:
    supplier = field("supplier_name", "Morton-Leach", ev("Morton-Leach"),
                     reasons=("low_field_confidence",))  # fmt: skip
    reasons = ("supplier_name:low_field_confidence", "R-ARITH-002:fail", "unread_marks")
    x = apply_memory(extraction(supplier, checked_number(), reasons=reasons),
                     memory_with(("Morton-Leach", None)))  # fmt: skip
    assert x.decision == Decision("human_review", ("R-ARITH-002:fail", "unread_marks"))


def test_a_retake_stays_a_retake() -> None:
    supplier = field("supplier_name", "Morton-Leach", ev("Morton-Leach"),
                     reasons=("low_field_confidence",))  # fmt: skip
    x = extraction(supplier, checked_number(), action="retake_photo", reasons=("document_cut_off",))
    assert apply_memory(x, memory_with(("Morton-Leach", None))).decision.action == "retake_photo"


def test_a_number_already_confirmed_for_the_supplier_is_a_possible_duplicate() -> None:
    supplier = field("supplier_name", "Morton-Leach", ev("Morton-Leach"))
    memory = memory_with(("Morton-Leach", "INV-2026-5857"))
    x = apply_memory(extraction(supplier, checked_number("inv-2026-5857")), memory)
    assert f"document_number:{DUPLICATE}" in x.decision.reasons
    # The same number from another supplier is not a duplicate.
    other = field("supplier_name", "Bailey Group", ev("Bailey Group"))
    x = apply_memory(extraction(other, checked_number()), memory_with(("Bailey Group", None)))
    assert x.decision == Decision("accept", ())


def test_a_number_of_an_unusual_shape_is_questioned_only_after_enough_history() -> None:
    supplier = field("supplier_name", "Morton-Leach", ev("Morton-Leach"))
    four = memory_with(*[("Morton-Leach", f"INV-2026-{n}") for n in range(1000, 1004)])
    assert apply_memory(extraction(supplier, checked_number("INV-2026-58457")), four).decision == (
        Decision("accept", ())
    )
    five = memory_with(*[("Morton-Leach", f"INV-2026-{n}") for n in range(1000, 1005)])
    x = apply_memory(extraction(supplier, checked_number("INV-2026-58457")), five)
    assert x.decision.reasons == (f"document_number:{SHAPE}",)
    shapes = ("INV-1", "2Y9M3d-614", "5293-673", "INV/24-52/636", "INV76884730")
    mixed = memory_with(*[("Morton-Leach", n) for n in shapes])
    assert apply_memory(extraction(supplier, checked_number("INV-2026-58457")), mixed).decision == (
        Decision("accept", ())
    )


def test_credit_notes_and_invoices_are_separate_number_series() -> None:
    # bench-v1 dev, crn-pdf-44004-plain: five confirmed invoice numbers made a correct credit
    # note's "CN-2023-3800" look unusual when the series were mixed.
    supplier = field("supplier_name", "Northwind Paper Co", ev("Northwind Paper Co"))
    memory = InMemorySuppliers()
    for n in range(1000, 1005):
        memory.confirm("Northwind Paper Co", f"INV-2026-{n}", "invoice")
    note = extraction(supplier, checked_number("CN-2023-3800"), kind="credit_note")
    assert apply_memory(note, memory).decision == Decision("accept", ())
    invoice = extraction(supplier, checked_number("CN-2023-3800"), kind="invoice")
    assert apply_memory(invoice, memory).decision.reasons == (f"document_number:{SHAPE}",)
    memory.confirm("Northwind Paper Co", "CN-2023-3800", "credit_note")
    again = extraction(supplier, checked_number("CN-2023-3800"), kind="credit_note")
    assert apply_memory(again, memory).decision.reasons == (f"document_number:{DUPLICATE}",)
