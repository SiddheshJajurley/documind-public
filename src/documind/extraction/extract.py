"""Extract the header fields (supplier name, document number, date, due date, currency,
subtotal, tax, total, amount paid) and line items from a page's tokens, validate them, and
decide: accept, human_review or retake_photo.

    lines      = group_lines(tokens)
    kind       = classify(lines)               invoice, receipt, credit or delivery note, ...
    candidates = find_candidates(lines)        values next to labels (the type's labels)
    fields     = resolve_all(candidates)       one value, conflict, or missing
    items      = find_line_items(lines)        rows, with row-level notes
    validation = validate(fields, items)       R-ARITH, R-TAX, R-PAY, R-DATE, R-REQ
    status     = line_items_status(...)        verified | unverified | absent
    fields     = review each field             uncertain OCR is cleared only by passing arithmetic
    decision   = combine with the photo's readability verdict

**OCR confidence vs field confidence** (proposal E.3), concretely: a field whose value tokens had
low OCR agreement needs review *unless* a validation rule that involves the field passed with
the value exactly as read. A total that equals subtotal + tax is confirmed by the page's own
arithmetic, whatever the OCR's doubts. A calibrated probability replaces this rule once labelled
data exists (ADR-0008).

**Line items** (docs/LINE_ITEMS_DESIGN.md): when the items do not sum to the subtotal
(R-ARITH-001) but another rule confirms the subtotal, the failure is blamed on the items, not the
subtotal. Unverified items then send the document to review (`line_items_required`, True by
default, ADR-0025). With it set to False, they are reported as `unverified`, never claimed to be
right, and the document can be accepted on its confirmed header fields. A document with no items
found (`absent`) is not blocked either way.

**Credit and delivery notes** (Stage 6.2, ADR-0039). Each type has the common fields plus its
own (`schemas.KIND_FIELDS`) and its own required set (`schemas.REQUIRED_BY_KIND`). A credit
note's amounts printed negative are read as positive credits, noted `printed_negative`, so the
invoice arithmetic applies unchanged. A delivery note's items are goods and quantities
(`find_quantity_items`), checked by R-QTY-001/002; a delivery note without items goes to review
(`line_items_absent`).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from documind.calibration.model import (
    default_calibrator,
    domain_of,
    field_features,
    page_features,
)
from documind.extraction import languages
from documind.extraction.candidates import Settings, find_candidates
from documind.extraction.doctype import DocumentType, classify
from documind.extraction.document_fields import (
    find_address,
    find_currency,
    find_supplier,
    net_terms,
)
from documind.extraction.identifiers import check_identifiers
from documind.extraction.line_items import (
    find_line_items,
    find_quantity_items,
    line_items_status,
)
from documind.extraction.model import (
    Evidence,
    Field,
    ItemReread,
    LineItem,
    Status,
    ValidationResult,
)
from documind.extraction.name_edges import NOTE as NAME_TRIMMED
from documind.extraction.name_edges import QUANTITY_NOTE, leading_quantity, trim, unglued
from documind.extraction.names import NOTE as NAME_CORRECTED
from documind.extraction.names import correct_words
from documind.extraction.resolver import resolve_all
from documind.extraction.settings import ExtractionSettings, proposer_uses
from documind.extraction.tokens import Line, Token, group_lines
from documind.normalize.amounts import AMOUNT_LOCALE
from documind.normalize.dates import parse_date
from documind.ocr.readability import UNCERTAIN_METHODS, Action, ReadabilityReport
from documind.proposers.apply import apply_all
from documind.proposers.apply import review_reasons as proposer_reasons
from documind.proposers.base import Page
from documind.schemas import KIND_FIELDS, REQUIRED_BY_KIND, UNROUTED, schema_id_for
from documind.validation.rules import validate

SCHEMA_ID = UNROUTED  # replaced by invoice/1.3.0 or receipt/1.3.0 once routed (documind.schemas)
# Rules whose pass confirms the exact values of the fields they involve. R-PAY-001 confirms
# the total only when the amount paid equals it, so it is handled separately.
CONFIRMING = frozenset({"R-ARITH-001", "R-ARITH-002", "R-TAX-001", "R-DATE-003", "R-QTY-002"})
# Output order: who, which document, when, then the money.
FIELD_ORDER = (
    "supplier_name",
    "document_number",
    "date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "amount_paid",
)
# Amounts read under their own labels that adjust the total, never output as fields (fix 3).
ADJUSTMENTS = {"service_charge": Decimal(1), "discount": Decimal(-1)}
ITEM_RULES = frozenset({"R-ARITH-001", "R-ARITH-003", "R-QTY-001"})
# No validation rule checks these: every OCR view must agree.
UNCONFIRMABLE = frozenset(
    {
        "supplier_name",
        "document_number",
        "original_invoice_number",
        "order_reference",
        "delivery_address",
    }
)
# Numbers read by OCR that only a per-supplier check could confirm (ADR-0026).
ID_FIELDS = ("document_number", "original_invoice_number", "order_reference")


@dataclass(frozen=True)
class Decision:
    action: str  # accept | human_review | retake_photo
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Extraction:
    page_size: tuple[float, float]  # width, height in the pixels the boxes use
    fields: dict[str, Field]
    line_items: list[LineItem]
    validation: list[ValidationResult]
    decision: Decision
    settings: ExtractionSettings = field(default_factory=ExtractionSettings)
    line_items_status: str = "absent"  # verified | unverified | absent
    item_reread: ItemReread | None = None  # set when the amount column was re-read (photos)
    schema_id: str = SCHEMA_ID
    document_type: DocumentType | None = None  # Stage 3.5 routing
    llm: dict | None = None  # what the LLM proposed and what was used (Stage 3.4)
    tagger: dict | None = None  # what the trained tagger proposed and what was used (Phase 5)
    # The same for any other proposer, by name (ADR-0052). Not in the JSON yet: the first new
    # proposer adds it to the output schema with a version bump.
    proposers: dict | None = None
    # What the confidence model saw for each field with a value, and the page's domain
    # (ADR-0062). Not in the JSON output: for scripts/build_calibration.py.
    confidence_features: dict | None = None
    confidence_domain: str | None = None
    # Schema 1.3.0 (audit F-04): the service charges (+) and discounts (-) printed once, which
    # R-ARITH-002 adds to the total; kept so a review re-checks the same arithmetic.
    adjustments: tuple[tuple[str, Decimal], ...] = ()

    def to_dict(self) -> dict:
        from documind.extraction.serialize import extraction_to_dict

        return extraction_to_dict(self)


def extract_fields(
    tokens: Sequence[Token],
    page_width: float,
    page_height: float,
    settings: ExtractionSettings | None = None,
    readability: ReadabilityReport | None = None,
) -> Extraction:
    settings = settings or ExtractionSettings()
    locale = AMOUNT_LOCALE.set(settings.decimal_hint)
    try:
        return _extract(tokens, page_width, page_height, settings, readability)
    finally:
        AMOUNT_LOCALE.reset(locale)


def _extract(
    tokens: Sequence[Token],
    page_width: float,
    page_height: float,
    settings: ExtractionSettings,
    readability: ReadabilityReport | None,
) -> Extraction:
    lines = group_lines(tokens)
    language = languages.detect(lines)
    if language is None:
        return _read(tokens, lines, None, page_width, page_height, settings, readability)
    page_language = languages.LANGUAGE.set(language)
    decimals = AMOUNT_LOCALE.set(settings.decimal_hint or ",")
    try:
        return _read(tokens, lines, language, page_width, page_height, settings, readability)
    finally:
        AMOUNT_LOCALE.reset(decimals)
        languages.LANGUAGE.reset(page_language)


def _read(
    tokens: Sequence[Token],
    lines: Sequence[Line],
    language: str | None,
    page_width: float,
    page_height: float,
    settings: ExtractionSettings,
    readability: ReadabilityReport | None,
) -> Extraction:
    kind = classify(lines, page_height)
    extra = KIND_FIELDS.get(kind.kind, ())
    labels = frozenset((*FIELD_ORDER, *extra, f"{kind.kind}_number", *ADJUSTMENTS))
    proven = document_date_order(tokens)
    order, source = (proven, "document") if proven else (settings.date_order, "configuration")
    if language is not None and not proven:
        order, source = "DMY", "language"  # German and French print the day first
    candidates, matches = find_candidates(
        lines, Settings(order, source, settings.decimal_hint, labels)
    )
    candidates, matches = _summary_adjustments_only(candidates, matches)
    fields = resolve_all(candidates, extra)
    fields["supplier_name"] = find_supplier(lines, matches, page_height, kind.kind)
    fields["currency"] = find_currency(tokens)
    if "delivery_address" in extra:
        fields["delivery_address"] = find_address(lines, matches)
    fields = {name: fields[name] for name in (*FIELD_ORDER, *extra)}
    fields = _unreadable_values(fields, matches)
    if fields["date"].status == Status.MISSING:
        fields["date"] = _single_date_on_page(fields["date"], lines, order)
    required = REQUIRED_BY_KIND.get(kind.kind, settings.required)
    page = Page(
        tuple(tokens),
        tuple(lines),
        page_width,
        page_height,
        kind.kind,
        order,
        _gaps(fields, settings, required, kind.kind),
    )
    before = fields
    fields, reports = apply_all(fields, page, proposer_uses(settings), settings)
    llm, tagger = reports.pop("llm", None), reports.pop("tagger", None)
    quantities = kind.kind == "delivery_note"
    items = find_quantity_items(lines, matches) if quantities else find_line_items(lines, matches)
    if kind.kind == "credit_note":
        fields, items = _as_credit(fields, items)
    items = _clean_names(items, tokens)
    net = net_terms(lines)
    adjustments = _adjustments(candidates)

    def check(fs: dict[str, Field]) -> list[ValidationResult]:
        today = settings.today or dt.date.today()
        return validate(fs, items, today, settings.tolerance, net, required, kind.kind, adjustments)

    fields = _restore_decimal_points(fields, check)
    validation = check(fields)
    withdrawn = _failed_llm_amounts(fields, validation)
    if withdrawn:  # ADR-0079: the rules' own field again, with a reason to review it
        fields |= {n: replace(before[n], notes=(*before[n].notes, WITHDRAWN)) for n in withdrawn}
        llm["used"] |= dict.fromkeys(withdrawn, "failed_arithmetic")
        validation = check(fields)
    status = line_items_status(items, validation, quantities)
    fields = {name: _review(f, validation, settings, required) for name, f in fields.items()}
    fields, features, domain = add_confidence(fields, readability, tokens, kind.kind)
    fields = _confidence_review(fields, settings, domain)
    fields = check_identifiers(fields, domain)  # ADR-0064: lifts ADR-0026 where proven
    decision = _decide(fields, validation, readability, status, settings, kind)
    if language is not None and decision.action != "retake_photo":
        # ADR-0074: the error target is proven on English documents only.
        decision = Decision("human_review", (*decision.reasons, f"language_unproven:{language}"))
    return Extraction(
        (page_width, page_height),
        fields,
        items,
        validation,
        decision,
        settings,
        status,
        schema_id=schema_id_for(kind.kind),
        document_type=kind,
        llm=llm,
        tagger=tagger,
        proposers=reports or None,
        confidence_features=features,
        confidence_domain=domain,
        adjustments=adjustments,
    )


WITHDRAWN = "llm_value_failed_arithmetic"
AMOUNTS = ("subtotal", "tax", "total", "amount_paid")
DATE_SPAN = 3  # words joined to read one date ("21 Oct 2026", "Oct 21, 2026")
LLM_FIELDS = (
    "supplier_name",
    "document_number",
    "date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "amount_paid",
)


def _failed_llm_amounts(
    fields: dict[str, Field], validation: Sequence[ValidationResult]
) -> list[str]:
    """Amounts the LLM filled that take part in a failed amount rule (ADR-0079). In E34 every
    wrong amount it filled did, and people should not be shown a number the page contradicts."""
    failed = {
        n
        for r in validation
        if r.outcome == "fail" and r.rule in ("R-ARITH-002", "R-PAY-001")
        for n in r.fields
    }
    return [n for n in AMOUNTS if n in failed and "proposed_by_llm" in fields[n].notes]


def _gaps(
    fields: dict[str, Field],
    settings: ExtractionSettings,
    required: tuple[str, ...] | None = None,
    kind: str | None = None,
) -> tuple[str, ...]:
    """Fields worth asking a model about: a conflict anywhere, or a field missing that the
    document should have (an invoice never prints "amount paid", a receipt rarely a due date:
    those are not gaps)."""
    wanted = {*(settings.required if required is None else required), "supplier_name"}
    if kind != "delivery_note":  # a delivery note's missing amounts are not gaps
        wanted |= {"subtotal", "tax"}
    return tuple(
        n
        for n in LLM_FIELDS
        if fields[n].status == Status.CONFLICT
        or (fields[n].status == Status.MISSING and n in wanted)
    )


def _as_credit(
    fields: dict[str, Field], items: list[LineItem]
) -> tuple[dict[str, Field], list[LineItem]]:
    """A credit note's amounts as positive credits: "-1,234.56", "(1,234.56)" or "1,234.56 CR"
    is a credit of 1,234.56, noted `printed_negative`. The arithmetic then holds as for an
    invoice (a credit note that mixes signs fails it and goes to review)."""

    def positive(v):
        return -v if isinstance(v, Decimal) and v < 0 else v

    def negative(v) -> bool:
        return isinstance(v, Decimal) and v < 0

    fields = {
        name: replace(f, value=-f.value, notes=(*f.notes, "printed_negative"))
        if name in MONEY and negative(f.value)
        else f
        for name, f in fields.items()
    }
    items = [
        replace(
            i,
            amount=positive(i.amount),
            unit_price=positive(i.unit_price),
            notes=(*i.notes, "printed_negative"),
        )
        if negative(i.amount) or negative(i.unit_price)
        else i
        for i in items
    ]
    return fields, items


def _summary_adjustments_only(candidates, matches):
    """A service charge or discount is a summary line: its label starts the line and its amount
    is on that line ("Service charge 5.000"). "Laser printer service visit 890.87" is an item
    whose name contains the word, and "Service Hours Rate" is a table header with no amount:
    neither is an adjustment. Such matches (and any amount read for them) are dropped, so those
    lines stay what they are."""
    with_amount = {
        e.box
        for c in candidates
        if c.field in ADJUSTMENTS and c.rule == "right_of_label"
        for e in c.evidence
        if e.role == "label"
    }
    dropped = [
        m
        for m in matches
        if m.field in ADJUSTMENTS
        and (m.line.tokens[0] is not m.tokens[0] or m.tokens[0].box not in with_amount)
    ]
    if not dropped:
        return candidates, matches
    boxes = {m.tokens[0].box for m in dropped}
    kept = [
        c
        for c in candidates
        if c.field not in ADJUSTMENTS
        or not any(e.role == "label" and e.box in boxes for e in c.evidence)
    ]
    return kept, [m for m in matches if not any(m is d for d in dropped)]


def _roles(evidence, by_box: dict, quantity_id: str | None, left_out: set[str]) -> tuple:
    """A name's words after trimming: the leading quantity "quantity", words left out "other"."""

    def role(e):
        if e.role != "description":
            return e
        token_id = by_box[e.box].id
        if token_id == quantity_id:
            return replace(e, role="quantity")
        return replace(e, role="other") if token_id in left_out else e

    return tuple(role(e) for e in evidence)


def _clean_names(items, tokens: Sequence[Token]):
    """Item names read by OCR: edges trimmed (extraction.name_edges), then words corrected
    (extraction.names, fix 3b). The evidence keeps every word as read: a word left out of the
    name gets the role "other", a leading quantity "quantity". Notes: `name_trimmed`,
    `quantity_from_name`, `name_corrected`. A name whose words cannot be traced back to its tokens
    one by one is left as it is. Supplier names are not corrected: they are mostly proper names
    ("Navarro", "Duran"), read right and then pulled to a dictionary word on bench-real dev
    (ADR-0049)."""
    by_box = {t.box: t for t in tokens}
    out = []
    for item in items:
        words = [by_box.get(e.box) for e in item.evidence if e.role == "description"]
        if not words or None in words or " ".join(w.text for w in words) != item.description:
            out.append(item)
            continue
        kept, left_out = trim(words)
        notes = list(item.notes)
        quantity = leading_quantity(kept, item.quantity, item.unit_price, item.amount)
        quantity_id = kept[0].id if quantity is not None else None
        if quantity is not None:
            kept = kept[1:]
            notes.append(QUANTITY_NOTE)
        text, corrected = correct_words(kept)
        if corrected:
            notes.append(NAME_CORRECTED)
        if kept and kept[0].method != "text_layer":
            cleaned = unglued(text)
            if left_out or cleaned != text:
                notes.append(NAME_TRIMMED)
            text = cleaned
        if text == item.description:
            out.append(item)
            continue

        out.append(
            replace(
                item,
                description=text,
                quantity=item.quantity if quantity is None else Decimal(quantity),
                evidence=_roles(item.evidence, by_box, quantity_id, left_out),
                notes=tuple(notes),
            )
        )
    return out


def _adjustments(candidates) -> tuple[tuple[str, Decimal], ...]:
    """A service charge (+) or discount (-) printed once, with one value: an adjustment of the
    total in R-ARITH-002. Several different values for one kind: none is used (the total then
    fails its check and goes to review, as before)."""
    out = []
    for name, sign in ADJUSTMENTS.items():
        values = {c.value for c in candidates if c.field == name and isinstance(c.value, Decimal)}
        if len(values) == 1:
            value = values.pop()
            out.append((name.replace("_", " "), sign * abs(value)))
    return tuple(out)


def _confidence_review(
    fields: dict[str, Field], settings: ExtractionSettings, domain: str | None = None
) -> dict[str, Field]:
    """A field below the confidence bar goes to review (`low_field_confidence`). The bar is the
    setting, raised to the calibrator's threshold for the page's domain (ADR-0062). A domain
    whose data do not prove the error target has no threshold: all its fields are low. Setting
    the bar to None turns off the global floor only, never the domain's proof."""
    bar = settings.min_field_confidence
    calibrator = default_calibrator()
    thresholds = calibrator.thresholds if calibrator is not None else None
    if thresholds is not None and domain is not None:
        own = thresholds.get(domain)
        bar = 1.01 if own is None else max(bar or 0.0, own)  # 1.01: no confidence is enough
    if bar is None:
        return fields
    return {
        name: replace(f, review_reasons=(*f.review_reasons, "low_field_confidence"))
        if f.value is not None and f.confidence is not None and f.confidence < bar
        else f
        for name, f in fields.items()
    }


def with_review(
    x: Extraction, field_reasons: dict[str, tuple[str, ...]], reasons: tuple[str, ...] = ()
) -> Extraction:
    """`x` with review reasons found after extraction (the text-layer check): per field, and for
    the whole document. The decision can only become stricter (audit F-03): the original one
    was made with the pages' readability verdict, which `x` does not keep, so re-deciding from
    the fields alone would drop it (a mixed PDF's unreadable scan page, a retake) and could turn
    review into accept. With nothing new, a retake stays a retake; otherwise every original reason
    stays, the new ones are added, and the document goes to a person."""
    fields = {
        name: replace(
            f, review_reasons=tuple(dict.fromkeys(f.review_reasons + field_reasons.get(name, ())))
        )
        for name, f in x.fields.items()
    }
    if x.decision.action == "retake_photo" and not reasons and not any(field_reasons.values()):
        return replace(x, fields=fields)
    fresh = _decide(fields, x.validation, None, x.line_items_status, x.settings, x.document_type)
    merged = tuple(dict.fromkeys(x.decision.reasons + fresh.reasons + reasons))
    decision = Decision("human_review" if merged else "accept", merged)
    return replace(x, fields=fields, decision=decision)


MONEY = ("subtotal", "tax", "total", "amount_paid")


def add_confidence(
    fields: dict[str, Field],
    readability: ReadabilityReport | None,
    tokens: Sequence[Token],
    kind: str | None = None,
) -> tuple[dict[str, Field], dict[str, dict[str, float]], str]:
    """Each field with a value gets the calibrated probability that it is right. Also returns
    each such field's features (kept on the Extraction, so scripts/build_calibration.py trains
    on exactly what is scored here) and the page's domain (ADR-0062)."""
    methods = [t.method for t in tokens]
    text_layer = bool(methods) and all(m == "text_layer" for m in methods)
    domain = domain_of(kind, text_layer)
    page = page_features(readability, methods, kind)
    features = {name: field_features(f, page) for name, f in fields.items() if f.value is not None}
    calibrator = default_calibrator()
    if calibrator is None:
        return fields, features, domain
    scored = {
        name: replace(f, confidence=round(calibrator.predict(features[name]), 4))
        if f.value is not None
        else f
        for name, f in fields.items()
    }
    return scored, features, domain


def _restore_decimal_points(fields: dict[str, Field], check) -> dict[str, Field]:
    """A money value read without its decimal point ("46354" for 463.54, "3827" for 38.27, both
    on blurry photo C_blurry 306) gets it back only if a rule that failed then passes: total =
    subtotal (+ tax), the tax rate, or the items' sum. The digits are exactly as printed; only the
    point is placed, two digits from the end, and only the arithmetic decides. Repeated, so a
    restored subtotal can then confirm a restored tax. Noted `decimal_point_restored`."""
    for _ in range(len(MONEY)):
        passed = {r.rule for r in check(fields) if r.outcome == "pass"}
        changed = False
        for name in MONEY:
            f = fields[name]
            if f.value is None or "no_decimal_separator" not in f.notes:
                continue
            trial = dict(fields)
            trial[name] = replace(
                f,
                value=(f.value / 100).quantize(Decimal("0.01")),
                notes=tuple(n for n in f.notes if n != "no_decimal_separator")
                + ("decimal_point_restored",),
                resolution="decimal_point_restored_by_arithmetic",
            )
            newly = {
                r.rule
                for r in check(trial)
                if r.outcome == "pass" and name in r.fields and r.rule in CONFIRMING
            } - passed
            if newly:
                fields, changed = trial, True
        if not changed:
            break
    return fields


def document_date_order(tokens: Sequence[Token]) -> str | None:
    """The day/month order this document itself proves, if any.

    A date such as 27/04/2026 can only be day-first. If every date on the page whose order the
    text decides agrees, that order settles the ambiguous ones (03/04/2026). It comes before
    the configured order: the page's own evidence beats a deployment default.
    """
    orders = set()
    for token in tokens:
        parsed = parse_date(token.text)
        if parsed is not None and parsed.order in ("DMY", "MDY") and parsed.decided_by == "text":
            orders.add(parsed.order)
    return orders.pop() if len(orders) == 1 else None


def _single_date_on_page(f: Field, lines, order: str | None) -> Field:
    """No labelled date: receipts print the date alone, next to the time. When the page shows
    exactly one distinct date, it is the document's date (resolution `single_date_on_page`).
    Two or more dates (a purchase date and a "return by" date), or one whose day/month order is
    unknown, leave it missing: nothing says which is meant. bench-wild dev: on 35 of 43 receipts
    the page shows one date, and it is the gold date (ADR-0054)."""
    found: dict[dt.date, tuple] = {}
    for line in lines:
        words = line.tokens
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + DATE_SPAN) + 1):
                span = words[start:end]
                parsed = parse_date(" ".join(t.text for t in span), order_hint=order)
                if parsed is None:
                    continue
                if parsed.value is None:
                    return f  # an ambiguous date: which one is meant is not known
                found.setdefault(parsed.value, span)
    if len(found) != 1:
        return f
    [(value, span)] = found.items()
    text = " ".join(t.text for t in span)
    evidence = tuple(Evidence.of("value", t) for t in span)
    return replace(
        f,
        value=value,
        status=Status.EXTRACTED,
        raw_text=text,
        evidence=evidence,
        resolution="single_date_on_page",
        notes=(*f.notes, "date_unlabelled"),
    )


def _unreadable_values(fields: dict[str, Field], matches) -> dict[str, Field]:
    """A field whose label is printed but whose value could not be read ("Subtotal" next to
    "15,89198") is not "absent": E14 had 82 documents accepted without a subtotal or due date
    the page prints. The note makes it a review reason."""
    labelled = {m.field for m in matches}
    return {
        name: replace(f, notes=(*f.notes, "label_without_value"))
        if f.status == Status.MISSING and name in labelled
        else f
        for name, f in fields.items()
    }


def _review(
    f: Field,
    validation: Sequence[ValidationResult],
    s: ExtractionSettings,
    required: Sequence[str] | None = None,
) -> Field:
    reasons: list[str] = [WITHDRAWN] if WITHDRAWN in f.notes else []
    if f.status == Status.MISSING:
        if f.name in (s.required if required is None else required):
            reasons.append("required_field_missing")
        elif "label_without_value" in f.notes:
            reasons.append("value_unreadable")
        return replace(f, review_reasons=tuple(reasons))
    if f.status == Status.CONFLICT:
        return replace(f, review_reasons=("field_conflict", *reasons))
    if f.status == Status.INFERRED:
        reasons.append("inferred_value")  # never auto-accepted in version 1 (decision M-7)
    if {"ambiguous_amount", "no_decimal_separator"} & set(f.notes):
        reasons.append("amount_format_uncertain")

    confirmed = tuple(
        r.rule
        for r in validation
        if r.outcome == "pass"
        and f.name in r.fields
        and (r.rule in CONFIRMING or (r.rule == "R-PAY-001" and r.observed == r.expected))
    )
    bar = s.min_agreement_unconfirmable if f.name in UNCONFIRMABLE else s.min_agreement
    uncertain = [
        e
        for e in f.evidence
        if e.role == "value" and (e.agreement < bar or e.method in UNCERTAIN_METHODS)
    ]
    if uncertain and not confirmed:
        reasons.append("uncertain_ocr")
    if (
        f.name in ID_FIELDS
        and s.review_ocr_document_number
        and any(e.role == "value" and e.method != "text_layer" for e in f.evidence)
    ):
        reasons.append("ocr_document_number_unchecked")
    if "thousands_joined" in f.notes and not confirmed:
        reasons.append("amount_format_uncertain")  # two words joined: only arithmetic vouches
    # A model's value never vouches for itself: only arithmetic can (ADR-0052).
    reasons += proposer_reasons(f.notes, confirmed)
    failed = [r.rule for r in validation if r.outcome == "fail" and f.name in r.fields]
    if confirmed:
        # A failed item sum says the items are wrong or incomplete, not that a subtotal another
        # rule confirmed is wrong: blame the items.
        failed = [rule for rule in failed if rule != "R-ARITH-001"]
    reasons += [f"failed:{rule}" for rule in failed]
    return replace(f, review_reasons=tuple(reasons), confirmed_by=confirmed)


def _complete_enough(readability: ReadabilityReport, fields: dict[str, Field]) -> bool:
    """A retake for a soft reason only: the photo is cut off at the frame (ADR-0056), or too
    many of its numbers are uncertain (ADR-0058). When the arithmetic confirms the total, the
    figures are there and read: it goes to review with that reason, never to accept. Measured:
    tight phone photos lose a footer, not the figures, and on real photos an "uncertain" amount
    is right as often as a certain one (bench-wild dev 93%, CORD dev 93%)."""
    if readability.fallback_action != Action.HUMAN_REVIEW:
        return False
    return bool({"R-ARITH-001", "R-ARITH-002"} & set(fields["total"].confirmed_by))


def _decide(
    fields: dict[str, Field],
    validation: Sequence[ValidationResult],
    readability: ReadabilityReport | None,
    items_status: str,
    settings: ExtractionSettings,
    document_type: DocumentType | None = None,
) -> Decision:
    if readability is not None and readability.action == Action.RETAKE_PHOTO:
        if not _complete_enough(readability, fields):
            return Decision("retake_photo", readability.reasons)
    reasons = [f"{name}:{r}" for name, f in fields.items() for r in f.review_reasons]
    reasons += [
        f"{r.rule}:fail"
        for r in validation
        if r.outcome == "fail"
        and r.rule not in ITEM_RULES  # item failures are the line-item status's business
        and not any(r.rule in x for x in reasons)
    ]
    if settings.line_items_required and items_status == "unverified":
        reasons.append("line_items_unverified")
    if items_status == "absent" and document_type and document_type.kind == "delivery_note":
        reasons.append("line_items_absent")  # a delivery note is its list of goods
    if readability is not None:
        # "Some number on the page was uncertain" is now judged field by field, with the
        # arithmetic; every other page-level reason (several receipts, marginal resolution,
        # unread marks...) still stands.
        reasons += [r for r in readability.reasons if r != "uncertain_numbers"]
    if document_type is not None and document_type.review_reason:
        reasons.append(document_type.review_reason)  # not an invoice or receipt (Stage 3.5)
    return Decision("human_review" if reasons else "accept", tuple(dict.fromkeys(reasons)))
