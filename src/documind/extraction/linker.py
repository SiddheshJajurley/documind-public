"""The evidence linker: given a value, find the words on the page that show it (Stage 3.3,
docs/PHASE3_DESIGN.md, experiment E05).

The label rules ground their own values as they find them. Anything else that proposes a value
(the small LLM of Stage 3.4, a human correction, an import) needs this: **a value that cannot be
found on the page is never accepted** (`value_not_grounded`).

Matching, per kind of value, over single words and runs of up to MAX_SPAN adjacent words on one
line ("EUR 1,234.56", "12 Mar 2026", "Daily Fresh Market"):
- **money:** the span parses (`parse_amount`) to the same Decimal: "1,234.56", "1.234,56",
  "EUR1234.56" all match 1234.56;
- **date:** the span parses (`parse_date`) to a reading equal to the date: "03/06/2026" matches
  both 3 June and 6 March (the order is the extractor's business, not the linker's);
- **text** (document number, supplier, currency): equal after case folding and dropping
  punctuation and spaces; one edit per 8 characters is allowed as `partial` (OCR noise), never
  as `located`.

Every match is returned (a total printed twice has two locations), best first.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from documind.extraction.tokens import Line, Token
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date

MAX_SPAN = 4  # words joined into one candidate span
PARTIAL_EDITS_PER = 8  # one edit allowed per this many characters, for "partial"


@dataclass(frozen=True)
class Grounding:
    status: str  # located | partial
    tokens: tuple[Token, ...]
    text: str  # the span as read

    @property
    def located(self) -> bool:
        return self.status == "located"


def _spans(lines: Sequence[Line]):
    for line in lines:
        words = line.tokens
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + MAX_SPAN) + 1):
                span = words[start:end]
                yield span, " ".join(t.text for t in span), "".join(t.text for t in span)


def _plain(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.casefold())


def _edits(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 2:
        return 99
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _same_money(text: str, value: Decimal) -> bool:
    parsed = parse_amount(text)
    if parsed is None:
        return False
    if parsed.value == value:
        return True
    # "1,234" can be one thousand two hundred thirty-four or 1.234: either reading may match.
    return parsed.ambiguous and any(
        (p := parse_amount(text, hint)) is not None and p.value == value for hint in (".", ",")
    )


def _same_date(text: str, value: dt.date) -> bool:
    parsed = parse_date(text)
    return parsed is not None and value in parsed.readings


def ground(value: object, lines: Sequence[Line]) -> list[Grounding]:
    """Every place on the page that shows `value` (Decimal, date or str), best first: located
    before partial, shorter spans before longer ones."""
    if value is None:
        return []
    found: list[Grounding] = []
    want = _plain(value) if isinstance(value, str) else ""
    for span, spaced, joined in _spans(lines):
        if isinstance(value, Decimal):
            status = (
                "located" if (_same_money(spaced, value) or _same_money(joined, value)) else None
            )
        elif isinstance(value, dt.date):
            status = "located" if _same_date(spaced, value) else None
        else:
            got = _plain(spaced)
            if not want or not got:
                status = None
            elif got == want:
                status = "located"
            elif _edits(got, want) <= max(1, len(want) // PARTIAL_EDITS_PER) and len(want) >= 4:
                status = "partial"
            else:
                status = None
        if status is None:
            continue
        found.append(Grounding(status, tuple(span), spaced))
    # A span that contains a shorter match at least as good ("EUR 1,234.56" around "1,234.56")
    # adds nothing. A located span is kept around a partial one: "Northwind Paper" (partial)
    # must not hide "Northwind Paper Co" (located), as it did in E05.
    sets = [{t.id for t in g.tokens} for g in found]
    kept = [
        g
        for g, ids in zip(found, sets, strict=True)
        if not any(
            o < ids and (other.located or not g.located)
            for other, o in zip(found, sets, strict=True)
        )
    ]
    kept.sort(key=lambda g: (not g.located, len(g.tokens)))
    return kept
