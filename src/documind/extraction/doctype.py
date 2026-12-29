"""What kind of document is this? Rule-based routing (Stage 3.5, docs/PHASE3_DESIGN.md).

Six answers:
- `invoice`, `receipt`: the schema to use (invoice/1.3.0, receipt/1.3.0);
- `credit_note`, `delivery_note` (Stage 6.2, ADR-0039): types of their own, decided by their
  title only ("CREDIT NOTE", "DELIVERY NOTE"), with their own fields and rules;
- `other`: a document that looks like an invoice but is not one: a quotation, purchase order,
  debit note, statement, pro forma invoice. **Never processed as an invoice**: a quotation's
  "total" is not a payable amount. Review: `document_type_other:<title>`;
- `unknown`: not enough signal either way. Review: `document_type_unknown`.

How: phrases with points, found in the text lines.
- A **title** in the top 30% of the page counts most ("INVOICE", "SALES RECEIPT").
- **Labels and wording** count less: "Invoice No", "Due date", "Payment terms" for invoices;
  "Receipt:", "Paid by card", "Change", "Thank you" for receipts.
- A credit or delivery note title in the header wins over everything, then an "other" title
  anywhere in the header ("PRO FORMA INVOICE" contains
  "invoice" and is still not an invoice).
- The winner needs MIN_POINTS and a lead of MIN_LEAD; otherwise `unknown`.
- **Narrow text** (ADR-0055): a page with no invoice evidence at all whose text is at most
  NARROW_TEXT_CHARS characters wide is a receipt (signal `narrow_text`). Receipt paper holds
  about 30-48 characters a line, an A4 invoice 70-100; the threshold is learned from CORD train
  receipts and FATURA train invoices (scripts/build_routing.py). On bench-wild dev, 40 of 100
  phone receipts carried no routing wording at all.
"""

from __future__ import annotations

import json
import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from documind.extraction import languages
from documind.extraction.tokens import Line

HEADER_SHARE = 0.30
MIN_POINTS = 2
MIN_LEAD = 2
TITLE_HEIGHT = 1.6  # a word this many times the median word height is large print
_ROUTING = json.loads((Path(__file__).parents[1] / "lexicon" / "routing.json").read_text())
NARROW_TEXT_CHARS = float(_ROUTING["narrow_text_chars"])  # learned: 54 (CORD/FATURA train)

OTHER_TITLES = (
    "pro forma invoice",
    "proforma invoice",
    "pro-forma invoice",
    "pro forma",
    "proforma",
    "quotation",
    "quote",
    "estimate",
    "purchase order",
    "debit note",
    "packing slip",
    "statement of account",
    "statement",
    "order confirmation",
    "remittance advice",
)
# Types of their own (Stage 6.2), by title alone: their wording ("Credit note no", "Original
# invoice", "Qty delivered") is too close to an invoice's to score.
TYPED_TITLES = {
    "credit_note": ("tax credit note", "credit note", "credit memo"),
    "delivery_note": ("delivery note", "dispatch note", "delivery docket"),
}
# (phrase, points); titles are only counted in the header.
INVOICE_TITLES = (("tax invoice", 3), ("invoice", 3), ("bill", 2))
RECEIPT_TITLES = (("sales receipt", 3), ("tax receipt", 3), ("receipt", 3), ("cash memo", 3))
INVOICE_WORDS = (  # (name, pattern, points)
    ("invoice no", r"\binvoice\s*(no|number|#|nr)\b", 2),
    ("due date", r"\bdue\s*date\b", 1),
    ("payment terms", r"\bpayment\s*terms\b", 1),
    ("net days", r"\bnet\s*\d{1,3}\b", 1),
    ("bill to", r"\bbill\s*to\b", 1),
    ("bank details", r"\b(iban|swift|bic)\b", 1),
)
RECEIPT_WORDS = (
    ("receipt no", r"\breceipt\s*(no|number|#|:)", 2),
    ("paid by", r"\bpaid\s*(by|with)\b", 2),
    ("cash or change", r"\b(cash|change|tendered)\b", 1),
    ("thank you", r"\bthank\s*you\b", 1),
    ("cashier", r"\b(cashier|till|register)\b", 1),
)


@dataclass(frozen=True)
class DocumentType:
    kind: str  # invoice | receipt | credit_note | delivery_note | other | unknown
    invoice_points: int
    receipt_points: int
    signals: tuple[str, ...]  # the phrases that counted, e.g. "title:invoice", "paid by"
    other_title: str | None = None

    @property
    def review_reason(self) -> str | None:
        if self.kind == "other":
            return f"document_type_other:{self.other_title}"
        if self.kind == "unknown":
            return "document_type_unknown"
        return None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "invoice_points": self.invoice_points,
            "receipt_points": self.receipt_points,
            "signals": list(self.signals),
            "other_title": self.other_title,
        }


def _text(line: Line) -> str:
    return " ".join(t.text for t in line.tokens).lower()


def _title(text: str, phrase: str) -> bool:
    """The phrase as whole words, making up most of the line (a title, not a sentence)."""
    found = re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text)
    return bool(found) and len(phrase) >= 0.5 * len(text.strip(" :#-"))


def _large_print(top: Sequence[Line], lines: Sequence[Line]) -> list[str]:
    """Runs of large words in the header, as extra header lines: a big "INVOICE" that shares a
    text line with the supplier's address is still a title (E06's unseen layout)."""
    heights = sorted(t.box.height for line in lines for t in line.tokens)
    median = heights[len(heights) // 2]
    runs: list[str] = []
    for line in top:
        run: list[str] = []
        for t in (*line.tokens, None):
            if t is not None and t.box.height >= TITLE_HEIGHT * median:
                run.append(t.text)
            elif run:
                runs.append(" ".join(run).lower())
                run = []
    return runs


def classify(lines: Sequence[Line], page_height: float) -> DocumentType:
    if not lines:
        return DocumentType("unknown", 0, 0, ())
    top = [line for line in lines if line.tokens[0].box.y0 < HEADER_SHARE * page_height]
    header = [_text(line) for line in top] + _large_print(top, lines)
    everything = [_text(line) for line in lines]
    for kind, phrases in TYPED_TITLES.items():
        for phrase in phrases:
            if any(_title(text, phrase) for text in header):
                return DocumentType(kind, 0, 0, (f"title:{phrase}",))
    for text in header:
        for phrase in OTHER_TITLES:
            if _title(text, phrase):
                return DocumentType("other", 0, 0, (f"title:{phrase}",), phrase)

    signals: list[str] = []
    language = languages.LANGUAGE.get()
    if language is not None:
        titled = languages.title_kind(language, header)
        if titled is not None:
            kind, title = titled
            other = title if kind == "other" else None
            return DocumentType(kind, 0, 0, (f"title:{title}",), other)
        everything = [f"{text}" for text in everything] + [
            languages.fold(text).replace(".", "").strip(" :#-") for text in (*header, *everything)
        ]

    def score(titles, words) -> int:
        points = 0
        for phrase, value in titles:
            if any(_title(text, phrase) for text in header):
                points += value
                signals.append(f"title:{phrase}")
                break
        for name, pattern, value in words:
            if any(re.search(pattern, text) for text in everything):
                points += value
                signals.append(name)
        return points

    invoice = score(
        INVOICE_TITLES, INVOICE_WORDS if language is None else languages.INVOICE_WORDS[language]
    )
    receipt = score(RECEIPT_TITLES, RECEIPT_WORDS)
    if max(invoice, receipt) < MIN_POINTS or abs(invoice - receipt) < MIN_LEAD:
        kind = "unknown"
    else:
        kind = "invoice" if invoice > receipt else "receipt"
    if kind == "unknown" and invoice == 0:
        width = text_width_chars(lines)
        if width is not None and width <= NARROW_TEXT_CHARS:
            kind = "receipt"
            signals.append("narrow_text")
    return DocumentType(kind, invoice, receipt, tuple(signals))


def text_width_chars(lines: Sequence[Line]) -> float | None:
    """The width of the page's text in median character widths: from the 2nd percentile of
    word left edges to the 98th of right edges (a stray word at the margin does not count),
    over words of two or more characters. None with fewer than 5 such words."""
    words = [t for line in lines for t in line.tokens if len(t.text) >= 2 and t.box.width > 0]
    if len(words) < 5:
        return None
    char = statistics.median(t.box.width / len(t.text) for t in words)
    left, right = sorted(t.box.x0 for t in words), sorted(t.box.x1 for t in words)
    k = max(1, len(words) // 50)
    return (right[-k] - left[k - 1]) / char
