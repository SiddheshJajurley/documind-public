"""Turn candidates into fields: one value per field, or an honest `conflict` / `missing`.

Candidates with the same normalized value agree, and their evidence is merged: a total printed
twice gives one field with two evidence regions. Different values are decided only by
recorded rules, in this order:
1. arithmetic (total only): the one total equal to subtotal + tax (tax excluded), to the
   subtotal (tax included), or to the amount paid;
2. label strength: "grand total" beats "total".
Otherwise the field is a conflict: no value, and every reading kept for the reviewer.

Split GST: CGST and SGST (or IGST) printed as separate tax lines, with no total-tax line.
The tax total is then their sum, status `inferred` with rule I-TAX-001. It is never `extracted`,
because no single printed number says it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from documind.extraction.model import Candidate, Field, Status

FIELDS = ("total", "subtotal", "tax", "date", "due_date", "document_number", "amount_paid")
TAX_COMPONENTS = ("cgst", "sgst", "igst")
TOLERANCE = Decimal("0")  # printed amounts agree exactly (see validation.rules)


def resolve_all(candidates: Sequence[Candidate], extra: Sequence[str] = ()) -> dict[str, Field]:
    """`extra`: fields of the document's type beyond the common ones (Stage 6.2)."""
    by_field: dict[str, list[Candidate]] = defaultdict(list)
    for c in candidates:
        by_field[c.field].append(c)

    names = (*FIELDS, *extra)
    fields = {name: _resolve(name, by_field.get(name, [])) for name in names if name != "total"}
    fields["tax"] = _split_tax(by_field.get("tax", [])) or fields["tax"]
    fields["total"] = _resolve(
        "total", by_field.get("total", []), arithmetic=_expected_totals(fields)
    )
    return fields


def _resolve(
    name: str, candidates: Sequence[Candidate], arithmetic: Sequence[tuple[Decimal, str]] = ()
) -> Field:
    if not candidates:
        return Field(name, None, Status.MISSING)
    groups: dict[object, list[Candidate]] = defaultdict(list)
    for c in candidates:
        groups[c.value if c.value is not None else ("ambiguous", c.raw_text)].append(c)

    if len(groups) == 1:
        [(value, group)] = groups.items()
        if isinstance(value, tuple):  # every reading was ambiguous (dates without an order)
            return Field(
                name,
                None,
                Status.CONFLICT,
                group[0].raw_text,
                candidates=tuple(group),
                notes=("ambiguous_reading",),
            )
        return _field(name, group, tuple(candidates), "single_value")

    for expected, rule in arithmetic:
        matching = [v for v in groups if isinstance(v, Decimal) and abs(v - expected) <= TOLERANCE]
        if len(matching) == 1:
            return _field(name, groups[matching[0]], tuple(candidates), f"arithmetic:{rule}")

    strongest = {v: max(c.strength for c in g) for v, g in groups.items()}
    top = max(strongest.values())
    winners = [v for v, s in strongest.items() if s == top]
    if len(winners) == 1 and not isinstance(winners[0], tuple):
        return _field(name, groups[winners[0]], tuple(candidates), "label_strength")
    return Field(name, None, Status.CONFLICT, candidates=tuple(candidates))


def _field(
    name: str, agreeing: Sequence[Candidate], everything: tuple[Candidate, ...], resolution: str
) -> Field:
    first = agreeing[0]
    notes = tuple(dict.fromkeys(n for c in agreeing for n in c.notes))
    evidence = tuple(e for c in agreeing for e in c.evidence)
    return Field(
        name, first.value, Status.EXTRACTED, first.raw_text, evidence, everything, resolution, notes
    )


def _expected_totals(fields: dict[str, Field]) -> list[tuple[Decimal, str]]:
    sub, tax, paid = (fields[k].value for k in ("subtotal", "tax", "amount_paid"))
    included = any(c.tax_included for c in fields["tax"].candidates)
    expected = []
    if isinstance(sub, Decimal):
        if included or tax is None:
            expected.append((sub, "R-ARITH-002 total = subtotal (tax included)"))
        if isinstance(tax, Decimal) and not included:
            expected.append((sub + tax, "R-ARITH-002 total = subtotal + tax"))
    if isinstance(paid, Decimal):
        expected.append((paid, "R-PAY-001 total = amount paid"))
    return expected


def _split_tax(candidates: Sequence[Candidate]) -> Field | None:
    components = [c for c in candidates if c.label in TAX_COMPONENTS]
    if len(components) < 2 or any(c.label not in TAX_COMPONENTS for c in candidates):
        return None
    if any(not isinstance(c.value, Decimal) for c in components):
        return None
    total = sum((c.value for c in components), Decimal("0"))
    return Field(
        "tax",
        total,
        Status.INFERRED,
        raw_text=" + ".join(c.raw_text for c in components),
        evidence=tuple(e for c in components for e in c.evidence),
        candidates=tuple(candidates),
        resolution="I-TAX-001 tax = sum of printed tax components",
        derived_from=tuple(c.label for c in components),
    )
