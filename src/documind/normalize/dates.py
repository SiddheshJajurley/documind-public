"""Parse printed dates, and say so when the day/month order cannot be known.

`03/04/2026` is 3 April (day first, India/UK/EU) or 4 March (month first, US). Both are valid,
so the honest result is "ambiguous, here are both readings" unless something decides the order:
- **the text itself**: `27/12/2026` can only be day-first, since there is no month 27;
- **an order hint** from elsewhere: another date on the same document, or the deployment's
  configured order.

Formats understood: `dd/mm/yyyy` and `mm/dd/yyyy` (separators `/ . -`, 2- or 4-digit year),
ISO `yyyy-mm-dd`, and named months (`21 Oct 2026`, `21-Oct-2026`, `Oct 21, 2026`,
`21 October 2026`).

A label glued to the date by OCR (":9/24/2016", "DATE:-27-02-2014", "Time:2016/06/20") is
read too: when the whole word is not a date, the part after its last ":" is tried, without
leading punctuation (bench-wild dev, ADR-0054).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}
# German and French month names (ADR-0074); none of them is another month in English.
MONTHS |= {
    name: number
    for number, names in enumerate(
        (
            ("januar", "jänner", "janvier", "janv"),
            ("februar", "février", "fevrier", "févr"),
            ("märz", "maerz", "mrz", "mars"),
            ("avril", "avr"),
            ("mai",),
            ("juni", "juin"),
            ("juli", "juillet", "juil"),
            ("août", "aout"),
            ("septembre",),
            ("oktober", "okt", "octobre"),
            ("novembre",),
            ("dezember", "dez", "décembre", "decembre", "déc"),
        ),
        start=1,
    )
    for name in names
}
_NUMERIC = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})")
_ISO = re.compile(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})")
_DAY_MONTH_NAME = re.compile(r"(\d{1,2})(?:\.|er)?[\s\-]+([^\W\d_]{3,9})\.?[\s\-,]+(\d{4})")
_MONTH_NAME_DAY = re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})")


@dataclass(frozen=True, slots=True)
class ParsedDate:
    value: dt.date | None  # None when ambiguous and nothing decided the order
    readings: tuple[dt.date, ...]  # every valid reading (two when ambiguous)
    order: str  # DMY | MDY | YMD | named | same (both orders give one date) | ambiguous
    decided_by: str  # "text" | "hint" | "" (undecided)
    raw: str

    @property
    def ambiguous(self) -> bool:
        return self.value is None


def parse_date(text: str, order_hint: str | None = None) -> ParsedDate | None:
    """`order_hint` is "DMY" or "MDY". Returns None when the text is not a valid date."""
    t = text.strip().rstrip(",.;")
    parsed = _parse(t, order_hint, text)
    if parsed is None and ":" in t:
        parsed = _parse(t.rsplit(":", 1)[1].lstrip(" -./"), order_hint, text)
    return parsed


def _parse(t: str, order_hint: str | None, raw: str) -> ParsedDate | None:

    if m := _ISO.fullmatch(t):
        d = _date(int(m[1]), int(m[2]), int(m[3]))
        return ParsedDate(d, (d,), "YMD", "text", raw) if d else None

    if m := _DAY_MONTH_NAME.fullmatch(t):
        month = MONTHS.get(m[2].lower())
        d = _date(int(m[3]), month, int(m[1])) if month else None
        return ParsedDate(d, (d,), "named", "text", raw) if d else None

    if m := _MONTH_NAME_DAY.fullmatch(t):
        month = MONTHS.get(m[1].lower())
        d = _date(int(m[3]), month, int(m[2])) if month else None
        return ParsedDate(d, (d,), "named", "text", raw) if d else None

    if m := _NUMERIC.fullmatch(t):
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        if year < 100:
            year += 2000  # two-digit years: this century; the raw text is kept
        day_first = _date(year, b, a)
        month_first = _date(year, a, b)
        if day_first and month_first:
            if day_first == month_first:
                return ParsedDate(day_first, (day_first,), "same", "text", raw)
            readings = (day_first, month_first)
            if order_hint == "DMY":
                return ParsedDate(day_first, readings, "DMY", "hint", raw)
            if order_hint == "MDY":
                return ParsedDate(month_first, readings, "MDY", "hint", raw)
            return ParsedDate(None, readings, "ambiguous", "", raw)
        if day_first:
            return ParsedDate(day_first, (day_first,), "DMY", "text", raw)
        if month_first:
            return ParsedDate(month_first, (month_first,), "MDY", "text", raw)
    return None


def _date(year: int, month: int | None, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day) if month else None
    except ValueError:
        return None
