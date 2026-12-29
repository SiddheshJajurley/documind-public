"""The check of identifiers read by OCR (ADR-0064, docs/OCR_IDENTIFIERS_DESIGN.md).

ADR-0026 sends every OCR'd document number to review, because no rule on the page can check it.
Since ADR-0028 a second OCR engine (RapidOCR) reads every word independently. On the train and
dev data, every wrong OCR'd number but one was read differently by it; the one other was an
amount taken as the number. So an identifier read by OCR is checked when:

1. **two readers agree exactly:** every OCR view agrees (agreement 1.0) and the second engine
   read exactly the same text, on every word of the value;
2. **it is shaped like an identifier:** it has a digit and is not an amount with a decimal mark
   or a date (DocuMind's own parsers).

It lifts `ocr_document_number_unchecked` only in a domain where `scripts/build_number_check.py`
proved it: the 95% upper bound of the error among the numbers that pass is at most 0.5%
(`lexicon/identifier_check.json`). Elsewhere the ADR-0026 rule stands.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import replace
from functools import cache
from pathlib import Path

from documind.extraction.model import Evidence, Field
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date

CHECK_FILE = Path(__file__).resolve().parents[1] / "lexicon" / "identifier_check.json"
UNCHECKED = "ocr_document_number_unchecked"
CHECKED = "identifier_checked"  # the note on a field the check cleared


def readers_agree(evidence: Iterable[Evidence]) -> bool:
    """Every value word read by OCR, with every view agreeing and the second engine reading
    exactly the same text. False when there is no value word, or the second engine missed one,
    or there was no second engine."""
    values = [e for e in evidence if e.role == "value"]
    return bool(values) and all(e.agreement >= 1.0 and e.engine == "agree" for e in values)


def identifier_shaped(value: str | None) -> bool:
    """Has a digit, and is neither an amount with a decimal mark ("90.31", "1,200.00") nor a
    date. A plain run of digits ("12345") is a fine invoice number."""
    if not value or not any(ch.isdigit() for ch in value):
        return False
    if parse_date(value) is not None:
        return False
    amount = parse_amount(value)
    return amount is None or "no_decimal_separator" in amount.notes


@cache
def proven_domains(path: Path = CHECK_FILE) -> frozenset[str]:
    """The domains (ADR-0062's) where the check is proven; none when the file is absent."""
    if not path.exists():
        return frozenset()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return frozenset(d for d, proof in raw.get("domains", {}).items() if proof.get("proven"))


def passes(f: Field) -> bool:
    return readers_agree(f.evidence) and identifier_shaped(
        f.value if isinstance(f.value, str) else None
    )


def check_identifiers(
    fields: dict[str, Field], domain: str | None, proven: frozenset[str] | None = None
) -> dict[str, Field]:
    """Fields under ADR-0026's rule lose it when the check passes in a proven domain."""
    proven = proven_domains() if proven is None else proven
    if domain not in proven:
        return fields
    out = {}
    for name, f in fields.items():
        if UNCHECKED in f.review_reasons and passes(f):
            f = replace(
                f,
                review_reasons=tuple(r for r in f.review_reasons if r != UNCHECKED),
                notes=(*f.notes, CHECKED),
            )
        out[name] = f
    return out
