"""Fields read from the whole document rather than next to one label: supplier name, currency,
and payment terms. Design: docs/PHASE1_COMPLETION_DESIGN.md, section 1.

**Supplier name.** A "Supplier:" / "Sold by:" label wins. Otherwise the header block: lines in
the top HEADER_SHARE of the page, up to the first line with a field label, keeping only the
text before any label ("Northwind Paper Co  Invoice No: ..." -> "Northwind Paper Co"), and of
that only the leading run of closely spaced words, so a misread label cannot extend the name.
Document titles ("INVOICE", and titles learned from FATURA train), "Key: value" lines
("Address:...", "Buyer :..."), lines starting with a digit (addresses) and lines with fewer than
two letters are excluded. A line with contact lines under it (fix 4: a learned key such as
"Email:", an email, a web address, a street number) heads a seller block, anywhere in the header:
the first such wins (ADR-0078: also with the contact key beside it, or in a second column; never
in the block under "Bill to:"; a one- or two-letter logo loses). Otherwise the tallest text
up to the first label wins, the topmost on a
near tie. **On a receipt** (ADR-0057), the shop's name heads the slip: the first line with at
least MIN_NAME_LETTERS letters above the first contact line (an address, a phone number, an
email or web address), skipping titles and "Key: value" lines. bench-wild dev: 31 of 100 phone
receipts right, against 25 with the invoice rule. No rule can confirm
a name, so OCR doubt on it always means review (extraction._review).

**Currency.** Every currency code or symbol printed on the page ("EUR", "€", "Rs", "₹1,800").
One currency -> extracted; several -> conflict; "$" alone (USD, CAD, AUD, SGD...) -> missing,
noted `currency_symbol_ambiguous`. Never taken from the user's location (FIN-14).

**Delivery address** (delivery notes, Stage 6.2). The block under a "Deliver to:" label: the
rest of the label's line, then up to ADDRESS_LINES lines below it that start in the label's
column, each cut at the first wide gap (a second column of the header is not the address). It
stops at a line with another label or a wide vertical gap. Like the supplier name, no rule can
confirm it.

**Payment terms.** "Net 30" printed on the page gives 30, used by rule R-DATE-003. It never
creates a due date on its own: terms may count from delivery, not from the invoice date.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from documind.extraction import languages
from documind.extraction.candidates import CURRENCY_WORDS
from documind.extraction.labels import LabelMatch, normalize
from documind.extraction.model import Evidence, Field, Status
from documind.extraction.tokens import Line, Token
from documind.normalize.amounts import parse_amount

HEADER_SHARE = 0.30
WORD_GAP = 2.0  # text heights: a wider gap ends the name (as for item descriptions)
NEAR_TIE = 0.9  # heights within 10% of the tallest count as equally tall: the topmost wins
ADDRESS_LINES = 4
CONTACT_LINES = 3  # a seller's contact lines start within this many lines under its name
MIN_NAME_LETTERS = 3  # a receipt's name line: fewer letters is a logo fragment or a number
PHONE_DIGITS = 7  # a line with this many digits is a phone number (a local number has 7)
# Learned from FATURA's training templates (scripts/build_supplier_lexicon.py): page titles and
# the keys of contact lines.
_SUPPLIER = json.loads((Path(__file__).parents[1] / "lexicon" / "supplier.json").read_text())
CONTACT_KEYS = frozenset(_SUPPLIER["contact_keys"])
TITLES = frozenset(
    {
        "invoice",
        "tax invoice",
        "receipt",
        "tax receipt",
        "sales receipt",
        "cash memo",
        "bill",
        "estimate",
        "quotation",
        "purchase order",
        "credit note",
        "tax credit note",
        "credit memo",
        "delivery note",
        "dispatch note",
        "delivery docket",
        *_SUPPLIER["titles"],  # "commercial invoice"
    }
)
SUPPLIER_LABELS = ("sold by", "supplier", "seller", "vendor", "from")
# Whose contact lines these are is not said by the key; the others in CONTACT_KEYS name the buyer.
OWN_CONTACT = frozenset({"address", "email", "site", "tel"})
BUYER_LABELS = frozenset(
    {"bill to", "billed to", "invoice to", "ship to", "sold to", "deliver to", "buyer", "customer"}
)
NET_TERMS = re.compile(r"\bnet\s*(\d{1,3})\b", re.IGNORECASE)


def find_supplier(
    lines: Sequence[Line], matches: Sequence[LabelMatch], page_height: float, kind: str = ""
) -> Field:
    labelled = _supplier_in_language(lines) or _supplier_by_label(lines)
    if labelled is not None:
        return labelled
    if kind == "receipt":
        return _receipt_supplier(lines)
    # A title such as "INVOICE" also matches a label (document number) but is the whole line:
    # it does not end the header block.
    real = [m for m in matches if not _is_title(m.line.text)]
    first_label = min((m.line.index for m in real), default=len(lines))
    label_starts: dict[int, int] = {}
    for m in real:
        label_starts.setdefault(m.line.index, m.line.tokens.index(m.tokens[0]))
    options = []
    # The page's usual text height: a tall logo must not widen the column it is compared with.
    usual = float(np.median([t.box.height for line in lines for t in line.tokens] or [0]))
    for line in lines:
        if line.box.y0 > HEADER_SHARE * page_height:
            break
        if line.box.y1 > HEADER_SHARE * page_height:
            continue  # a tall logo reaching below the header ends nothing
        if _is_title(line.text):
            continue  # "COMMERCIAL INVOICE": its last word is a label, the rest is no name
        runs = _runs(line.tokens[: label_starts.get(line.index, len(line.tokens))])
        for k, whole in enumerate(runs):
            tokens = _before_contact(whole)
            text = " ".join(t.text for t in tokens).strip(" :-")
            if not tokens or _is_title(text) or tokens[0].text[:1].isdigit():
                continue
            if sum(ch.isalpha() for ch in text) < 2 or _key_value(tokens):
                continue
            if _is_buyer_label(text):
                continue  # "Bill to Address:" is a label, not a name with its address beside it
            height = float(np.median([t.box.height for t in tokens]))
            if _in_buyer_block(lines, line.index, tokens[0], min(height, usual)):
                continue
            contact = (
                len(tokens) < len(whole)
                or (k + 1 < len(runs) and _contact_key(runs[k + 1]) in OWN_CONTACT)
                # A second column needs a contact key: a table's "Qty" has numbers under it, which
                # look like street numbers.
                or (
                    _contact_below(lines, line.index, tokens[0], min(height, usual))
                    if k == 0
                    else _own_contact_under(lines, line.index, tokens)
                )
            )
            if k == 0 or contact:  # a second column counts only when it heads a contact block
                options.append((contact, line.index <= first_label, height, line.index, tokens))
    # A line with contact lines under it heads a seller (or buyer) block: the first such wins.
    # Otherwise the header block up to the first label, as before: tallest, topmost on a tie.
    # A logo read as one or two letters ("VW") loses to a name of the same block.
    with_contact = [o for o in options if o[0]]
    with_contact = [
        o for o in with_contact if _letters("".join(t.text for t in o[4])) >= MIN_NAME_LETTERS
    ] or with_contact
    pool = with_contact or [o for o in options if o[1]]
    if not pool:
        return Field("supplier_name", None, Status.MISSING)
    if with_contact:
        tokens = min(pool, key=lambda o: o[3])[4]
        return _text_field(tokens, (), "header_block", ("chosen_by_layout", "contact_below"))
    tallest = max(o[2] for o in pool)
    tokens = min((o for o in pool if o[2] >= NEAR_TIE * tallest), key=lambda o: o[3])[4]
    return _text_field(tokens, (), "header_block", ("chosen_by_layout",))


def _runs(tokens: Sequence[Token]) -> list[Sequence[Token]]:
    """The line's groups of closely spaced words: its columns."""
    runs = []
    while tokens:
        run = _leading_run(tokens)
        runs.append(run)
        tokens = tokens[len(run) :]
    return runs


def _contact_key(tokens: Sequence[Token]) -> str | None:
    """The key of a "Key: value" run ("Address:13 High St" -> "address")."""
    key = re.match(r"\(?([A-Za-z][A-Za-z ._-]{0,15}?)\s*:", " ".join(t.text for t in tokens))
    return " ".join(key[1].lower().split()) if key else None


def _before_contact(tokens: Sequence[Token]) -> Sequence[Token]:
    """The words before a contact key on the same line: "Fernandez PLC Address:29 Gary Village"."""
    for k in range(1, len(tokens)):
        if _contact_key(tokens[k : k + 2]) in OWN_CONTACT:
            return tokens[:k]
    return tokens


def _is_buyer_label(text: str) -> bool:
    """ "Bill to", "BILL_TO:", "Bill to Address:"."""
    words = normalize(text).replace("_", " ").strip(" :").removesuffix(" address")
    return words in BUYER_LABELS


def _in_buyer_block(lines: Sequence[Line], index: int, first: Token, height: float) -> bool:
    """Whether this line belongs to the block under "Bill to:": going up this column, line by
    line without a gap, the buyer's label comes first. "Buyer :Russell King" on one line starts a
    block only when an address follows it: the seller's name may be the next line."""
    top, below = first.box.y0, [first]
    for line in reversed(lines[:index]):
        run = next(
            (r for r in _runs(line.tokens) if abs(r[0].box.x0 - first.box.x0) <= 2 * height), None
        )
        if run is None:
            continue
        if top - run[0].box.y1 > 2 * height:
            return False
        head, _, value = " ".join(t.text for t in run).partition(":")
        if _is_buyer_label(head):
            return not value.strip() or below[0].text[:1].isdigit()
        top, below = run[0].box.y0, run
    return False


def _own_contact_under(lines: Sequence[Line], index: int, name: Sequence[Token]) -> bool:
    """For a second column, which may be centred or right-aligned: a run that overlaps the name,
    within CONTACT_LINES lines, starts with a contact key ("Address:98324 Espinoza View")."""
    x0, x1 = name[0].box.x0, name[-1].box.x1
    return any(
        run[0].box.x0 < x1 and run[-1].box.x1 > x0 and _contact_key(run) in OWN_CONTACT
        for line in lines[index + 1 : index + 1 + CONTACT_LINES]
        for run in _runs(line.tokens)
    )


def _receipt_supplier(lines: Sequence[Line]) -> Field:
    """The first name-like line above the receipt's first contact line."""
    for line in lines:
        text = " ".join(t.text for t in line.tokens)
        if _is_contact(line.tokens):
            break
        if _letters(text) < MIN_NAME_LETTERS or normalize(text) in TITLES:
            continue
        if _key_value(line.tokens):
            continue
        tokens = _leading_run(line.tokens)
        return _text_field(tokens, (), "receipt_header", ("chosen_by_layout",))
    return Field("supplier_name", None, Status.MISSING)


def _is_contact(tokens: Sequence[Token]) -> bool:
    """A contact line: a learned contact key ("Tel:"), an email or web address, a street number
    followed by a word, or a phone number."""
    text = " ".join(t.text for t in tokens)
    key = re.match(r"\(?([A-Za-z][A-Za-z ._-]{0,15}?)\s*:", text)
    if key and " ".join(key[1].lower().split()) in CONTACT_KEYS:
        return True
    if "@" in text or re.search(r"(?i)\bwww\.|https?:", text):
        return True
    if len(tokens) > 1 and tokens[0].text.isdigit() and _letters(tokens[1].text) >= 2:
        return True
    return sum(ch.isdigit() for ch in text) >= PHONE_DIGITS and _letters(text) <= len(text) // 3


def _key_value(tokens: Sequence[Token]) -> bool:
    """A "Key: value" line ("Buyer :Russell King", "Address:840 Anderson", "Email:x@y"): a word
    followed by a colon among the first two words. A company name has no colon."""
    head = " ".join(t.text for t in tokens[:2])
    return re.match(r"[^\W\d][\w .-]{0,20}?\s*:", head) is not None


def _contact_below(lines: Sequence[Line], index: int, first: Token, height: float) -> bool:
    """Whether one of the next CONTACT_LINES lines that start in this line's column is a
    contact line: a key learned from FATURA train ("Address:", "Email:", "Tel:"), an email, a
    web address, or a street number followed by a word."""
    below = 0
    for line in lines[index + 1 :]:
        start = next((t for t in line.tokens if abs(t.box.x0 - first.box.x0) <= 2 * height), None)
        if start is None:
            continue
        below += 1
        if below > CONTACT_LINES:
            return False
        tokens = line.tokens[line.tokens.index(start) :]
        text = " ".join(t.text for t in tokens)
        key = re.match(r"\(?([A-Za-z][A-Za-z ._-]{0,15}?)\s*:", text)
        if key and " ".join(key[1].lower().split()) in CONTACT_KEYS:
            return True
        if "@" in text or re.search(r"(?i)\bwww\.|https?:", text):
            return True
        if len(tokens) > 1 and tokens[0].text.isdigit() and _letters(tokens[1].text) >= 2:
            return True
    return False


def _letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text)


def find_address(lines: Sequence[Line], matches: Sequence[LabelMatch]) -> Field:
    labels = [m for m in matches if m.field == "delivery_address"]
    if not labels:
        return Field("delivery_address", None, Status.MISSING)
    label = labels[0]
    height = label.tokens[0].box.height
    x0 = label.tokens[0].box.x0
    # Lines where another label starts in the address's column: the next field, not the address.
    # A label in the header's other column ("Date:" at the right) shares the line and is cut off.
    labelled = {m.line.index for m in matches if abs(m.tokens[0].box.x0 - x0) <= 2 * height}
    parts: list[Sequence[Token]] = []
    rest = [t for t in label.line.tokens[label.end :] if t.text not in (":", "-")]
    # The label's own line: only words right after it ("Deliver to: Harbour View Dental"); the
    # header's other column ("PO Number: ...") shares the line.
    if rest and rest[0].box.x0 - label.tokens[-1].box.x1 <= WORD_GAP * height:
        parts.append(_leading_run(rest))
    previous = label.line
    for line in lines[label.line.index + 1 : label.line.index + 1 + ADDRESS_LINES]:
        if line.index in labelled or line.box.y0 - previous.box.y1 > 2.5 * height:
            break
        near = (k for k, t in enumerate(line.tokens) if abs(t.box.x0 - x0) <= 2 * height)
        start = next(near, None)
        if start is None:
            break
        parts.append(_leading_run(line.tokens[start:]))
        previous = line
    if not parts:
        return Field("delivery_address", None, Status.MISSING, notes=("label_without_value",))
    text = ", ".join(" ".join(t.text for t in run).strip(" ,") for run in parts)
    evidence = tuple(e for run in parts for e in _evidence(run)) + tuple(
        Evidence.of("label", t) for t in label.tokens
    )
    return Field(
        "delivery_address", text, Status.EXTRACTED, text, evidence, resolution="address_block"
    )


def _leading_run(tokens: Sequence[Token]) -> Sequence[Token]:
    """The closely spaced words that start the line. A label OCR misread ("Invotee No:") does
    not stop the name, but the wide gap before it does (bench-v0 dev, inv-scan-1013)."""
    if not tokens:
        return tokens
    height = sorted(t.box.height for t in tokens)[len(tokens) // 2]
    end = 1
    while end < len(tokens) and tokens[end].box.x0 - tokens[end - 1].box.x1 <= WORD_GAP * height:
        end += 1
    return tokens[:end]


def _is_title(text: str) -> bool:
    if normalize(text) in TITLES:
        return True
    return languages.LANGUAGE.get() is not None and (
        languages.fold(text).strip(" :#-.") in languages.TITLES
    )


def _supplier_in_language(lines: Sequence[Line]) -> Field | None:
    """German or French: the name under "Verkäufer" / "Fournisseur", alone on its line. "Key:
    value" lines before it are skipped, except "Name: ...", which is the name."""
    language = languages.LANGUAGE.get()
    if language is None:
        return None
    for k, line in enumerate(lines):
        if len(line.tokens) != 1 or (
            languages.word(line.tokens[0]) not in languages.SUPPLIER_LABELS[language]
        ):
            continue
        for below in lines[k + 1 : k + 1 + CONTACT_LINES + 1]:
            first, rest = below.tokens[0], below.tokens[1:]
            if first.text in ("Name:", "Nom:") and rest:
                return _text_field(rest, line.tokens, "label", ())
            if not _key_value(below.tokens) and not first.text[:1].isdigit():
                return _text_field(_leading_run(below.tokens), line.tokens, "label", ())
    return None


def _supplier_by_label(lines: Sequence[Line]) -> Field | None:
    for k, line in enumerate(lines):
        words = [normalize(t.text) for t in line.tokens]
        for phrase in SUPPLIER_LABELS:
            size = len(phrase.split())
            if " ".join(words[:size]) != phrase:
                continue
            # "From" needs a colon: "From 9 to 5" is not a label.
            if phrase == "from" and not line.tokens[0].text.endswith(":"):
                continue
            label, rest = line.tokens[:size], [t for t in line.tokens[size:] if t.text != ":"]
            if not rest and k + 1 < len(lines):
                rest = list(lines[k + 1].tokens)
            if rest:
                return _text_field(rest, label, "label", ())
    return None


def find_currency(tokens: Sequence[Token]) -> Field:
    found: dict[str, list[Token]] = {}
    dollar = False
    for token in tokens:
        word = normalize(token.text).strip("()[]")
        if word in CURRENCY_WORDS:
            code = CURRENCY_WORDS[word]  # None for "$"
        else:
            parsed = parse_amount(token.text)
            code = parsed.currency if parsed is not None else None
        if code:
            found.setdefault(code, []).append(token)
        elif "$" in token.text:
            dollar = True
    if len(found) == 1:
        [(code, where)] = found.items()
        return Field("currency", code, Status.EXTRACTED, where[0].text, _evidence(where))
    if len(found) > 1:
        evidence = _evidence([t for where in found.values() for t in where])
        return Field("currency", None, Status.CONFLICT, None, evidence, notes=tuple(sorted(found)))
    notes = ("currency_symbol_ambiguous",) if dollar else ()
    return Field("currency", None, Status.MISSING, notes=notes)


def net_terms(lines: Sequence[Line]) -> int | None:
    """N from "Net N" payment terms, when the page states exactly one such N."""
    days = {int(m[1]) for line in lines for m in NET_TERMS.finditer(line.text)}
    return days.pop() if len(days) == 1 else None


def _text_field(
    value_tokens: Sequence[Token], label: Sequence[Token], rule: str, notes: tuple[str, ...]
) -> Field:
    text = " ".join(t.text for t in value_tokens).strip(" :-")
    evidence = _evidence(value_tokens) + tuple(Evidence.of("label", t) for t in label)
    return Field(
        "supplier_name", text, Status.EXTRACTED, text, evidence, resolution=rule, notes=notes
    )


def _evidence(tokens: Sequence[Token]) -> tuple[Evidence, ...]:
    return tuple(Evidence.of("value", t) for t in tokens)
