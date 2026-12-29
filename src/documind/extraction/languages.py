"""German and French invoices: their words, used only on a page in that language (ADR-0074).

`detect` names the page's language from invoice words that English pages do not print. When it
finds none, LANGUAGE stays None and every other module reads exactly as before: the English
lexicon is not touched. When it finds one, for the length of that extraction:
- labels, document titles, table headings and supplier labels of that language are read, before
  the English ones ("Total HT" is the subtotal, not the total);
- "1.234" is 1234 (decimal comma) and 03.04.2026 is 3 April, unless the page or the caller says
  otherwise;
- **the document always goes to review** (`language_unproven:de`). The error target was proven
  on English documents only, so nothing here may be accepted automatically yet.

Words are compared folded: lower case, no accents ("Échéance" = "echeance").
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from contextvars import ContextVar

from documind.extraction.tokens import Line, Token

LANGUAGE: ContextVar[str | None] = ContextVar("page_language", default=None)
MIN_MARKERS = 3  # different words of the language on the page

MARKERS = {
    "de": frozenset(
        """rechnung rechnungsnummer rechnungsnr rechnungs-nr rechnungsdatum rechnungsbetrag
        rechnungsempfanger handelsrechnung rechnungskorrektur gutschrift umsatzsteuer mwst
        mehrwertsteuer ust ust-idnr ust-id-nr steuernummer betrag gesamtbetrag nettobetrag
        bruttobetrag endbetrag zwischensumme menge einzelpreis beschreibung bezeichnung
        kundennummer kunden-nr lieferant kaufer verkaufer lieferdatum leistungsdatum wahrung
        zahlbar uberweisung bankverbindung geschaftsfuhrer bestellung beleg-nr belegnummer
        beleg-datum seite""".split()
    ),
    "fr": frozenset(
        """facture avoir tva ttc ht montant quantite echeance d'echeance reglement paiement siret
        siren unitaire designation libelle acompte client livraison facturation virement
        l'article taxe""".split()
    ),
}
# An English page may quote a few of these words (a German supplier's "USt-IdNr" and "GmbH" in the
# footer): the language needs more of its own words than there are English ones.
ENGLISH = frozenset(
    """invoice amount due number quantity payment subtotal tax bill customer receipt price balance
    paid vat gst description""".split()
)

# Per language and field, stronger first, as in labels.LABELS.
LABELS: dict[str, dict[str, tuple[str, ...]]] = {
    "de": {
        "total": (
            "rechnungssumme brutto",
            "gesamtbetrag brutto",
            "gesamtsumme brutto",
            "gesamt brutto",
            "summe brutto",
            "bruttobetrag",
            "bruttosumme",
            "rechnungsendbetrag",
            "rechnungsbetrag",
            "rechnungsgesamtbetrag",
            "gesamtrechnungsbetrag",
            "endbetrag",
            "endsumme",
            "gesamtsumme",
            "gesamtbetrag",
            "rechnungssumme",
            "gesamt",
            "zahlbetrag",
            "zu zahlender betrag",
            "zu zahlen",
        ),
        "subtotal": (
            "rechnungssumme netto",
            "rechnungssumme ohne ust",
            "rechnungssumme ohne mwst",
            "gesamtbetrag netto",
            "gesamtsumme netto",
            "gesamt netto",
            "summe netto",
            "netto gesamt",
            "nettosumme",
            "nettobetrag",
            "zwischensumme",
        ),
        "tax": (
            "summe umsatzsteuer",
            "summe mwst",
            "summe ust",
            "gesamtbetrag umsatzsteuer",
            "gesamtbetrag mwst",
            "steuerbetrag",
            "umsatzsteuerbetrag",
            "mwst-betrag",
            "ust-betrag",
            "zzgl umsatzsteuer",
            "zzgl mehrwertsteuer",
            "zzgl mwst",
            "zzgl ust",
            "inkl umsatzsteuer",
            "inkl mehrwertsteuer",
            "inkl mwst",
            "inkl ust",
            "umsatzsteuer",
            "mehrwertsteuer",
            "mwst",
            "ust",
            "steuerbasisbetrag ust",  # a tax only with its amount after the base (TAX_BASE)
        ),
        "date": (
            "rechnungsdatum",
            "datum der rechnung",
            "belegdatum",
            "beleg-datum",
            "ausstellungsdatum",
            "datum",
        ),
        "due_date": (
            "falligkeitsdatum",
            "fallig am",
            "fallig bis",
            "zahlbar bis",
            "zu zahlen bis",
            "zahlungsziel",
            "falligkeit",
        ),
        "document_number": (
            "rechnungsnummer",
            "rechnungsnr",
            "rechnungs-nr",
            "rechnungs-nummer",
            "belegnummer",
            "belegnr",
            "beleg-nr",
        ),
    },
    "fr": {
        "total": (
            "montant total ttc",
            "total ttc",
            "montant ttc",
            "total general",
            "net a payer",
            "total a payer",
            "montant a payer",
        ),
        "subtotal": (
            "montant total ht",
            "total net ht",
            "total ht",
            "total hors taxes",
            "total hors taxe",
            "montant ht",
            "sous-total ht",
            "sous-total",
            "sous total",
        ),
        "tax": (
            "montant total tva",
            "total des taxes",
            "total taxes",
            "total tva",
            "montant tva",
            "montant de la tva",
            "dont tva",
            "tva",
        ),
        "date": (
            "date de facturation",
            "date de la facture",
            "date de facture",
            "date facture",
            "date d'emission",
            "date",
        ),
        "due_date": (
            "date d'echeance",
            "date echeance",
            "date limite de paiement",
            "a payer avant le",
            "a regler avant le",
            "echeance",
        ),
        "document_number": (
            "numero de facture",
            "numero de la facture",
            "numero facture",
            "n de facture",
            "n facture",
            "no facture",
            "no de facture",
            "ref facture",
        ),
    },
}
# Read and consumed, never a field: they contain a label's word.
NOT_A_FIELD: dict[str, tuple[str, ...]] = {
    "de": (
        "gesamtbetrag der zuschlage",
        "gesamtbetrag der abschlage",
        "gesamt menge",
        "ust %",
        "mwst %",
        "bestellung nr",
        "lieferung nr",
        "lieferschein nr",
        "auftrag nr",
        "kunden nr",
    ),
    "fr": (
        "date de livraison",
        "date de commande",
        "date de reglement",
        "date de paiement",
        "date de prelevement",
        "date d'echeance de prelevement",
        "prix total",
        "taux tva",
        "taux de tva",
        "n tva",
        "n de tva",
        "numero de tva",
        "code tva",
        "base tva",
        "exoneration de tva",
    ),
}
# Beside a money label these say how it is taxed: "Rechnungssumme Brutto (inkl. USt.) 235,62".
QUALIFIERS = {
    "de": frozenset(
        f"{how} {tax}"
        for how in ("inkl", "incl", "exkl", "excl", "ohne", "zzgl", "mit")
        for tax in ("ust", "mwst", "umsatzsteuer", "mehrwertsteuer")
    ),
    "fr": frozenset({"ttc", "ht", "hors taxes", "toutes taxes comprises", "tva comprise"}),
}
# A title that carries the number itself: "Handelsrechnung (380) Nr. 471102 vom 05.06.2018",
# "Facture FA-2017-0009", "Avoir n° 12 du 03/04/2024".
NUMBER_TITLE = {
    "de": re.compile(r"\w*rechnung|rechnungskorrektur|gutschrift|stornorechnung"),
    "fr": re.compile(r"facture|avoir"),
}
NUMBER_WORDS = frozenset({"nr", "nummer", "no", "n", "numero"})
DATED = {"de": "vom", "fr": "du"}

# "Steuerbasisbetrag USt. 19% 198,00 37,62": the first amount is the base, never the tax.
TAX_BASE = frozenset({"steuerbasisbetrag ust"})
# A discount or surcharge row names its tax rate ("Abschlag ... 19 % UST (S) -1,00"): not a tax.
ADJUSTMENT_ROWS = {
    "de": frozenset({"abschlag", "zuschlag", "rabatt", "skonto", "abzgl"}),
    "fr": frozenset({"remise", "rabais", "ristourne", "escompte"}),
}

HEADER_WORDS: dict[str, dict[str, str]] = {
    "de": {
        "beschreibung": "description",
        "bezeichnung": "description",
        "artikelbezeichnung": "description",
        "artikelbeschreibung": "description",
        "artikel": "description",
        "leistung": "description",
        "menge": "quantity",
        "anzahl": "quantity",
        "einzelpreis": "unit_price",
        "stuckpreis": "unit_price",
        "nettopreis": "unit_price",
        "preis": "unit_price",
        "betrag": "amount",
        "gesamtpreis": "amount",
        "gesamt": "amount",
        "nettobetrag": "amount",
        "nettowert": "amount",
        "summe": "amount",
    },
    "fr": {
        "description": "description",
        "designation": "description",
        "libelle": "description",
        "article": "description",
        "produit": "description",
        "quantite": "quantity",
        "qte": "quantity",
        "unitaire": "unit_price",
        "montant": "amount",
        "total": "amount",
    },
}
# Page titles, never a supplier's name.
TITLES = frozenset(
    {"rechnung", "handelsrechnung", "gutschrift", "rechnungskorrektur", "lieferschein", "original"}
    | {"facture", "avoir", "bon de livraison", "duplicata"}
)
SUPPLIER_LABELS = {
    "de": ("rechnungsersteller", "rechnungssteller", "verkaufer"),
    "fr": ("fournisseur", "vendeur", "emetteur"),
}
# Document types by title: the whole line is the title (a "Lieferschein: L-12" line on an invoice
# is a reference, not a title).
TYPED_TITLES = {
    "rechnungskorrektur": "credit_note",
    "stornorechnung": "credit_note",
    "gutschrift": "credit_note",
    "avoir": "credit_note",
    "lieferschein": "delivery_note",
    "bon de livraison": "delivery_note",
}
OTHER_TITLES = frozenset(
    {"angebot", "kostenvoranschlag", "auftragsbestatigung", "mahnung", "zahlungserinnerung"}
    | {"proforma-rechnung", "proformarechnung", "kontoauszug"}
    | {"devis", "bon de commande", "facture proforma", "facture pro forma", "releve de compte"}
)
INVOICE_WORDS = {
    "de": (
        ("rechnung nr", r"\brechnungs?-?\s*(nr|nummer)\b|\w*rechnung\s*(\(.*\)\s*)?nr\b", 2),
        ("title:rechnung", r"^\w*rechnung$", 3),
        ("beleg nr", r"\bbeleg-?\s*(nr|nummer)\b", 1),
        ("rechnungsdatum", r"\brechnungsdatum\b", 1),
        ("zahlbar", r"\b(zahlbar|fallig)", 1),
        ("bank details", r"\b(iban|bic)\b", 1),
    ),
    "fr": (
        ("facture no", r"\bfacture\s*(n|no|numero)?\b\W*\S*\d", 2),
        ("title:facture", r"^facture$", 3),
        ("date facture", r"\bdate (de |de la )?factur(e|ation)\b", 1),
        ("echeance", r"\becheance\b", 1),
        ("bank details", r"\b(iban|bic)\b", 1),
    ),
}


def fold(text: str) -> str:
    """Lower case without accents, and with a plain apostrophe."""
    plain = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    return "".join(ch for ch in plain if not unicodedata.combining(ch))


def word(token: Token) -> str:
    """The token as a label word: folded, no dots, no marks at either end ("(inkl." -> "inkl",
    "N°" -> "n")."""
    text = fold(token.text).replace(".", "")
    return re.sub(r"^[^\w%]+|[^\w%]+$", "", text)


def detect(lines: Sequence[Line]) -> str | None:
    """The page's language: "de", "fr", or None for English and everything else."""
    words = {word(t) for line in lines for t in line.tokens}
    found = {language: len(words & markers) for language, markers in MARKERS.items()}
    best = max(found, key=lambda language: found[language])
    others = max([n for language, n in found.items() if language != best], default=0)
    if found[best] < MIN_MARKERS or found[best] <= max(others, len(words & ENGLISH)):
        return None
    return best


def _lookup(language: str) -> dict[str, tuple[str | None, int]]:
    table: dict[str, tuple[str | None, int]] = {}
    for field, phrases in LABELS[language].items():
        for rank, phrase in enumerate(phrases):
            # 50: stronger than any English label the page may also carry ("VAT", "Total").
            table[phrase] = (field, 50 + len(phrases) - rank)
    table.update({phrase: (None, 0) for phrase in NOT_A_FIELD[language]})
    return table


LOOKUP = {language: _lookup(language) for language in LABELS}
MAX_WORDS = 5


def label_at(
    language: str, tokens: Sequence[Token], i: int, previous: tuple[str | None, int]
) -> tuple[str | None, str, int, int] | None:
    """The label that starts at token `i`: (field, phrase, strength, words), field None for words
    to consume. `previous`: the last label's field and the index just after it."""
    for size in range(min(MAX_WORDS, len(tokens) - i), 0, -1):
        phrase = " ".join(word(t) for t in tokens[i : i + size])
        if previous[1] == i and previous[0] in ("total", "subtotal"):
            if phrase in QUALIFIERS[language]:
                return None, phrase, 0, size
        if phrase in LOOKUP[language]:
            field, strength = LOOKUP[language][phrase]
            return field, phrase, strength, size
    return _number_title(language, tokens, i)


def _number_title(
    language: str, tokens: Sequence[Token], i: int
) -> tuple[str, str, int, int] | None:
    if not NUMBER_TITLE[language].fullmatch(word(tokens[i])):
        return None
    end = i + 1
    while end < len(tokens) and tokens[end].text.startswith("("):  # "(380)", "(Selbst ... )"
        while end < len(tokens) and not tokens[end].text.endswith(")"):
            end += 1
        end += 1
    if end < len(tokens) and word(tokens[end]) in NUMBER_WORDS:
        return "document_number", "title number", 60, end + 1 - i
    # The title alone is a label only right beside a number: "Rechnung gemäß Bestellung Nr. 5"
    # is a sentence; "Total de la facture 24.99" is an amount.
    beside = tokens[end].text if end < len(tokens) else ""
    if re.search(r"\d{2}", beside) and not re.fullmatch(r"\W*[\d.,]*\d[.,]\d{2}\W*", beside):
        return "document_number", "title", 40, end - i
    return None


def dated_after(language: str, tokens: Sequence[Token], end: int) -> int | None:
    """The index of "vom" / "du" in "Nr. 471102 vom 05.06.2018", for a number label ending at
    `end`: the word after the number."""
    k = end + 1
    while end < len(tokens) and not word(tokens[end]):  # a separate ":"
        end, k = end + 1, k + 1
    return k if k < len(tokens) and word(tokens[k]) == DATED[language] else None


def title_kind(language: str, header: Sequence[str]) -> tuple[str, str] | None:
    """(kind, title) when a header line is the title of a credit note, a delivery note or a
    document that is not an invoice."""
    for text in header:
        plain = fold(text).strip(" :#-.")
        if plain in OTHER_TITLES:
            return "other", plain
        if plain in TYPED_TITLES:
            return TYPED_TITLES[plain], plain
        # "Rechnungskorrektur (384) Nr. RK21012345", "Avoir AV-2017-0005". A "Gutschrift (Selbst
        # ausgestellte Rechnung)" is an invoice the buyer writes, not a credit note.
        first, _, rest = plain.partition(" ")
        if TYPED_TITLES.get(first) == "credit_note" and "rechnung" not in rest:
            if re.match(r"(\(\d+\) )?(n\S{0,5} ?)?\S*\d", rest):
                return "credit_note", first
    return None
