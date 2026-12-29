"""German and French invoices (ADR-0074). The pages here are written for the tests; the layouts are
not copied from the public samples the words were checked on."""

import datetime as dt
from decimal import Decimal

import pytest

from documind.domain.geometry import BBox
from documind.extraction import languages
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token, group_lines
from documind.normalize.dates import parse_date
from documind.pipeline.pages import PAGE_MARKER

SETTINGS = ExtractionSettings(date_order="MDY", today=dt.date(2026, 12, 31))


def page(*lines: list[tuple[float, str]]) -> list[Token]:
    tokens = []
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                box = BBox(x, y, x + 12 * len(word), y + 22)
                tokens.append(Token(f"t{len(tokens)}", word, box, 1.0, "text_layer"))
                x += 12 * len(word) + 10
    return tokens


def run(*lines, settings=SETTINGS):
    return extract_fields(page(*lines), 900, 1200, settings)


GERMAN = (
    [(20, "Nordwind Papier GmbH")],
    [(20, "Rechnung")],
    [(20, "Rechnungs-Nr.: RE-2026-118"), (500, "Rechnungsdatum: 03.04.2026")],
    [(20, "Kundennummer: 5512"), (500, "Fällig am: 03.05.2026")],
    [(20, "Bezeichnung"), (400, "Menge"), (520, "Einzelpreis"), (720, "Betrag")],
    [(20, "Druckerpapier"), (400, "10"), (520, "120,00"), (720, "1.200,00")],
    [(20, "Ordner"), (400, "4"), (520, "8,50"), (720, "34,00")],
    [(20, "Nettobetrag"), (720, "1.234,00")],
    [(20, "zzgl. MwSt. 19%"), (720, "234,46")],
    [(20, "Rechnungsbetrag"), (720, "1.468,46")],
)
FRENCH = (
    [(20, "Atelier Bleu SARL")],
    [(20, "Facture n° FA-2026-31 du 03/04/2026")],
    [(20, "Date d’échéance : 03/05/2026")],
    [(20, "Désignation"), (400, "Quantité"), (720, "Montant")],
    [(20, "Chaise en bois"), (400, "10"), (720, "1 200,00")],
    [(20, "Lampe"), (400, "2"), (720, "34,00")],
    [(20, "Total HT"), (720, "1 234,00")],
    [(20, "TVA 20%"), (720, "246,80")],
    [(20, "Total TTC"), (720, "1 480,80")],
)


def values(x) -> dict:
    return {name: f.value for name, f in x.fields.items()}


def test_a_german_invoice_is_read() -> None:
    x = run(*GERMAN)
    v = values(x)
    assert v["document_number"] == "RE-2026-118"
    assert v["date"] == dt.date(2026, 4, 3)  # day first, although this deployment is MDY
    assert v["due_date"] == dt.date(2026, 5, 3)
    assert (v["subtotal"], v["tax"], v["total"]) == (
        Decimal("1234.00"),
        Decimal("234.46"),
        Decimal("1468.46"),
    )
    assert v["supplier_name"] == "Nordwind Papier GmbH"
    assert x.document_type.kind == "invoice"
    assert [i.amount for i in x.line_items] == [Decimal("1200.00"), Decimal("34.00")]


def test_a_french_invoice_is_read() -> None:
    x = run(*FRENCH)
    v = values(x)
    assert v["document_number"] == "FA-2026-31"
    assert v["date"] == dt.date(2026, 4, 3)
    assert v["due_date"] == dt.date(2026, 5, 3)
    assert (v["subtotal"], v["tax"], v["total"]) == (
        Decimal("1234.00"),
        Decimal("246.80"),
        Decimal("1480.80"),
    )
    assert x.document_type.kind == "invoice"


@pytest.mark.parametrize(("lines", "language"), [(GERMAN, "de"), (FRENCH, "fr")])
def test_another_language_is_never_accepted_automatically(lines, language) -> None:
    decision = run(*lines).decision
    assert decision.action == "human_review"
    assert f"language_unproven:{language}" in decision.reasons


def test_an_english_page_with_a_few_german_words_stays_english() -> None:
    lines = (
        [(20, "Nordwind Papier GmbH")],
        [(20, "Invoice No: RE-2026-118"), (500, "Invoice Date: 21 Oct 2026")],
        [(20, "Description"), (400, "Quantity"), (720, "Amount")],
        [(20, "Paper"), (400, "10"), (720, "1,200.00")],
        [(20, "Total"), (720, "1,200.00")],
        [(20, "Steuernummer 12/345 USt-IdNr. DE123456789 Bankverbindung")],
    )
    assert languages.detect(group_lines(page(*lines))) is None
    x = run(*lines)
    assert x.fields["total"].value == Decimal("1200.00")
    assert not any(r.startswith("language") for r in x.decision.reasons)


def test_the_language_does_not_leak_into_the_next_document() -> None:
    run(*GERMAN)
    assert languages.LANGUAGE.get() is None


def test_the_totals_table_gives_its_last_row() -> None:
    x = run(
        *GERMAN[:7],
        [(20, "Warenwert"), (300, "Nettobetrag"), (520, "MwSt-Betrag"), (720, "Endbetrag")],
        [(20, "1.200,00"), (300, "1.200,00"), (520, "228,00"), (720, "1.428,00")],
        [(20, "34,00"), (300, "34,00"), (520, "2,38"), (720, "36,38")],
        [(20, "1.234,00"), (300, "1.234,00"), (520, "230,38"), (720, "1.464,38")],
    )
    v = values(x)
    assert (v["subtotal"], v["tax"], v["total"]) == (
        Decimal("1234.00"),
        Decimal("230.38"),
        Decimal("1464.38"),
    )


def test_the_taxed_base_is_not_the_tax() -> None:
    x = run(*GERMAN[:7], [(20, "MwSt. 19%"), (400, "1.234,00"), (720, "234,46")])
    assert x.fields["tax"].value == Decimal("234.46")


def test_a_reference_to_an_order_is_not_the_invoice_number() -> None:
    x = run(*GERMAN[:2], *GERMAN[3:], [(20, "Rechnung gemäß Bestellung Nr. 2026-4711")])
    assert x.fields["document_number"].value is None


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Rechnungskorrektur Nr. RK-77 vom 05.03.2026", "credit_note"),
        ("Lieferschein", "delivery_note"),
        ("Angebot", "other"),
        ("Gutschrift (Selbst ausgestellte Rechnung) Nr. 471 vom 05.03.2026", "invoice"),
    ],
)
def test_german_titles_decide_the_type(title: str, kind: str) -> None:
    assert run(GERMAN[0], [(20, title)], *GERMAN[2:]).document_type.kind == kind


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("15. März 2026", dt.date(2026, 3, 15)),
        ("3 août 2026", dt.date(2026, 8, 3)),
        ("1er février 2026", dt.date(2026, 2, 1)),
        ("7. Dezember 2026", dt.date(2026, 12, 7)),
    ],
)
def test_german_and_french_month_names(text: str, value: dt.date) -> None:
    assert parse_date(text).value == value


def test_page_markers_in_german() -> None:
    assert PAGE_MARKER.search("Seite 2 von 3").groups() == ("2", "3")


def test_an_amount_beside_the_title_is_not_the_invoice_number() -> None:
    x = run(FRENCH[0], [(20, "Total de la facture 24.99")], *FRENCH[2:])
    assert x.fields["document_number"].value is None
