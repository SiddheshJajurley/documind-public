"""Field labels: which words on a line say "the value next to me is the total" (or date, ...).

Matching is on normalized text (lowercase, surrounding `:#.` removed) over 1-3 consecutive
tokens; longer labels are tried first, so "grand total" wins over "total" and "due date" is
never read as "date". Labels that look like a field but are not ("unit price", "total items")
map to `None`: matching them consumes the words so nothing else can claim them.

The lexicon is English. It was written knowing the synthetic generators' labels; the tests
also use labels the generators never print, so it is not only tuned to them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from documind.extraction import languages
from documind.extraction.tokens import Line, Token
from documind.text.align import levenshtein

# Earlier = stronger, within a field. Strength breaks ties between conflicting values.
LABELS: dict[str, tuple[str, ...]] = {
    "total": (
        "grand total",
        "total amount",
        "total payable",
        "net payable",
        "amount payable",
        "bill amount",
        "invoice total",
        "balance due",  # bench-real dev (FATURA), ADR-0046
        "total",
    ),
    "subtotal": ("sub total", "sub-total", "subtotal"),  # "SUB_TOTAL" reads as "sub total"
    "tax": (
        "total tax",
        "total vat",
        "total gst",
        "tax vat",  # "TAX:VAT (3.22%):" (FATURA, ADR-0046)
        "incl vat",
        "incl gst",
        "incl tax",
        "sales tax",
        "cgst",
        "sgst",
        "igst",
        "vat",
        "gst",
        "tax",
    ),
    "date": ("invoice date", "bill date", "receipt date", "date"),
    "due_date": ("payment due", "due date", "due by", "pay by"),
    "document_number": (
        "receipt no",
        "receipt number",
        "invoice no",
        "invoice number",
        "bill no",
        "bill number",
        "inv no",
        "receipt",
        "invoice",
    ),
    "amount_paid": ("amount paid", "paid by card", "paid by cash", "paid"),
    # Stage 6.2: fields of credit notes and delivery notes only (`find_labels(..., fields)`).
    "original_invoice_number": (
        "original invoice no",
        "original invoice number",
        "original invoice",
        "against invoice",
        "credited invoice",
    ),
    "order_reference": (
        "purchase order no",
        "order no",
        "order number",
        "order ref",
        "your order",
        "po no",
        "po number",
        "po",
    ),
    "delivery_address": ("delivery address", "deliver to", "delivered to", "ship to"),
    "total_quantity": ("total quantity", "total qty", "total units"),
    # Not fields: amounts that adjust the total in R-ARITH-002 (fix 3). Learned labels add more
    # (src/documind/lexicon/labels_learned.json).
    "service_charge": ("service charge", "service"),
    "discount": ("discount",),
    # A credit or delivery note's own number: `document_number` on that type only. On an
    # invoice, "Delivery no: D-1" is not the invoice's number.
    "credit_note_number": ("credit note no", "credit note number", "credit no"),
    "delivery_note_number": (
        "delivery note no",
        "delivery note number",
        "delivery no",
        "delivery number",
    ),
}
# Fields read under another field's name (see "credit_note_number").
ALIASES = {"credit_note_number": "document_number", "delivery_note_number": "document_number"}
# Phrases that must not be read as a field label.
NOT_A_FIELD: tuple[str, ...] = (
    "unit price",
    "total items",  # "total qty" / "total quantity": the delivery notes' field, consumed elsewhere
    "payment terms",
)
MAX_LABEL_WORDS = 3


@dataclass(frozen=True, slots=True)
class LabelMatch:
    field: str
    phrase: str
    strength: int  # higher is stronger
    tokens: tuple[Token, ...]
    line: Line
    end: int  # index in line.tokens just after the label
    approximate: bool = False  # read with one or two letters wrong ("Recegt" for "Receipt")

    @property
    def tax_included(self) -> bool:
        return self.field == "tax" and self.phrase.startswith(("incl", "inkl", "dont"))


def normalize(text: str) -> str:
    return text.lower().strip().strip(":#.").replace(".", "")


def _label_word(text: str) -> str:
    """A word as a label: also without stray symbols at either end. OCR put a mark before
    "SUBTOTAL" ("�SUBTOTAL"), the label was missed, and the subtotal line became an item.
    Not used for currency signs, which are symbols themselves (see normalize)."""
    # A label written as one word, "SUB_TOTAL" or "TAX:VAT": the inner mark between letters is a
    # space (bench-real dev, ADR-0046).
    word = re.sub(r"(?<=[a-z])[_:](?=[a-z])", " ", normalize(text))
    start, end = 0, len(word)
    while start < end and not word[start].isalnum():
        start += 1
    while end > start and not word[end - 1].isalnum():
        end -= 1
    return word[start:end]


_LOOKUP: dict[str, tuple[str | None, int]] = {}
for _field, _phrases in LABELS.items():
    for _rank, _phrase in enumerate(_phrases):
        _LOOKUP[_phrase] = (_field, len(_phrases) - _rank)
for _phrase in NOT_A_FIELD:
    _LOOKUP[_phrase] = (None, 0)

# Labels learned from training data (scripts/build_lexicon.py, fix 3): weaker than every built-in
# label (strength 0), never redefine one, are not used for approximate matching, and count only
# on a line that also carries an amount-shaped number (`_number_beside`).
LEARNED_PATH = Path(__file__).parents[1] / "lexicon" / "labels_learned.json"
LEARNED: dict[str, str | None] = {}
if LEARNED_PATH.exists():
    for _phrase, _entry in json.loads(LEARNED_PATH.read_text(encoding="utf-8"))["labels"].items():
        _field = _entry["meaning"] if _entry["meaning"] in LABELS else None  # cash, change: none
        if _phrase not in _LOOKUP:
            LEARNED[_phrase] = _field
            _LOOKUP[_phrase] = (_field, 0)


def find_labels(line: Line, fields: frozenset[str] | None = None) -> list[LabelMatch]:
    """All label matches on a line, left to right, longest phrase first at each position.

    `fields`: the fields this document type has (None: all). A label of another field is read
    and consumed like a `NOT_A_FIELD` phrase, so an invoice reads exactly as before Stage 6.2:
    "Total qty" never becomes "total", and "Order no" claims nothing."""
    language = languages.LANGUAGE.get()
    if language is not None:
        return _find_in_language(language, line, fields)
    matches, i, tokens = [], 0, line.tokens
    while i < len(tokens):
        for size in range(min(MAX_LABEL_WORDS, len(tokens) - i), 0, -1):
            phrase = " ".join(_label_word(t.text) for t in tokens[i : i + size])
            hit = _LOOKUP.get(phrase)
            if hit is not None and phrase in LEARNED and not _number_beside(tokens, i, size):
                hit = None  # a learned label counts only on a line that carries a number
            if hit is not None:
                field, strength = hit
                if field is not None and (fields is None or field in fields):
                    matches.append(
                        LabelMatch(
                            ALIASES.get(field, field),
                            phrase,
                            # Strongest of the number labels: "Credit note no" over "Invoice no".
                            strength + 100 * (field in ALIASES),
                            tokens[i : i + size],
                            line,
                            i + size,
                        )
                    )
                i += size
                break
        else:
            hit = _approximate(_label_word(tokens[i].text))
            if hit is not None and (fields is None or hit[0] in fields):
                field, phrase, strength = hit
                matches.append(
                    LabelMatch(field, phrase, strength, tokens[i : i + 1], line, i + 1, True)
                )
            i += 1
    return matches


def _find_in_language(language: str, line: Line, fields: frozenset[str] | None) -> list[LabelMatch]:
    """`find_labels` on a German or French page: that language's labels first, then the built-in
    English ones. No learned labels and no approximate matching: both were made on English
    pages, where another language's words are not in the way."""
    matches: list[LabelMatch] = []
    tokens, i = line.tokens, 0
    first = languages.word(tokens[0])
    adjustment = first in languages.ADJUSTMENT_ROWS[language]
    if len(tokens) == 2 and first == languages.DATED[language]:
        # "vom 05.03.2018" alone, under a long title line.
        return [LabelMatch("date", "dated", 30, tokens[:1], line, 1)]
    previous: tuple[str | None, int] = (None, -1)

    def add(field: str | None, phrase: str, strength: int, size: int) -> None:
        nonlocal i, previous
        wanted = field is not None and (fields is None or field in fields)
        if wanted and not (adjustment and field == "tax"):
            matches.append(
                LabelMatch(
                    ALIASES.get(field, field),
                    phrase,
                    strength,
                    tokens[i : i + size],
                    line,
                    i + size,
                )
            )
        i += size
        previous = (field, i)

    while i < len(tokens):
        hit = languages.label_at(language, tokens, i, previous)
        if hit is None:
            for size in range(min(MAX_LABEL_WORDS, len(tokens) - i), 0, -1):
                phrase = " ".join(_label_word(t.text) for t in tokens[i : i + size])
                if phrase in _LOOKUP and phrase not in LEARNED:
                    field, strength = _LOOKUP[phrase]
                    hit = (field, phrase, strength, size)
                    break
        if hit is None:
            i += 1
            continue
        add(*hit)
        if hit[0] == "document_number":
            at = languages.dated_after(language, tokens, i)
            if at is not None:  # "Nr. 471102 vom 05.06.2018"
                i = at
                add("date", "dated", 60, 1)
    return matches


AMOUNT_SHAPE = re.compile(r"[^\w]?\d[\d.,]*[^\w]?")


def _number_beside(tokens: tuple[Token, ...], start: int, size: int) -> bool:
    """An amount-shaped word on the line, outside the label: "Debit 50.000" is a payment line;
    "Debit Note No: DN-4000" is not (a learned receipt label met on another document type)."""
    rest = (*tokens[:start], *tokens[start + size :])
    return any(AMOUNT_SHAPE.fullmatch(t.text) for t in rest)


def _approximate(word: str) -> tuple[str, str, int] | None:
    """A one-word label read with a letter or two wrong: "Recegt" -> "receipt" (E19, blurry
    photos 301 and 306 lost their receipt number this way). Only words and labels of 5+ letters,
    at most 1 edit for a label of 5-6 letters or 2 for 7+, and only if exactly one label is that
    close: short words are too easily confused. The value next to it must still parse as the
    field's type."""
    if len(word) < 5 or not word.isalpha():
        return None
    best, found = 3, []
    for phrase, (field, strength) in _LOOKUP.items():
        if " " in phrase or field is None or len(phrase) < 5 or phrase in LEARNED:
            continue
        allowed = 1 if len(phrase) <= 6 else 2  # by the label's length: "receipt" allows 2
        if abs(len(phrase) - len(word)) > allowed:
            continue
        d = levenshtein(word, phrase)
        if d > allowed:
            continue
        if d < best:
            best, found = d, [(field, phrase, strength)]
        elif d == best:
            found.append((field, phrase, strength))
    return found[0] if len(found) == 1 else None
