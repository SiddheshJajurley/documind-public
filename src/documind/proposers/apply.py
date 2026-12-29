"""The core that every proposer goes through (ADR-0052). Safety is enforced here, not by models:

1. **Grounding.** A proposal's words must be on the page: the words it points at (`token_ids`),
   or the words the evidence linker finds for its text (`extraction.linker`). Otherwise it is
   dropped (`not_on_the_page`).
2. **The same parsers.** The value is parsed from those page words by the rules' own parsers
   (amounts in the configured locale, dates in the page's date order). A model never hands in a
   typed value; words that do not parse are dropped (`not_parsed`).
3. **Modes.** "fill": a field the rules left missing or in conflict takes the value. "check": in
   addition, a field where the model disagrees with the value found is marked; that is a review
   reason.
4. **Never self-confirming.** A filled value carries the proposer's note; `extract._review` makes
   it a review reason unless a rule (the arithmetic) confirms it.
5. **Agreement recorded.** Each report lists the fields where the model read the value already
   found (`agrees`), and the field gets a note (`agrees_note`: "model_agrees" for the tagger).
   The confidence model can use it as evidence (ADR-0067); it is never a review reason.

Proposers run in the configured order: a field the first one filled is only checked by the next.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from documind.extraction.candidates import CURRENCY_WORDS
from documind.extraction.labels import normalize
from documind.extraction.linker import ground
from documind.extraction.model import Evidence, Field, Status
from documind.extraction.tokens import Token
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date
from documind.proposers.base import Answer, Page, Proposal, Proposer, ProposerUnavailable, Use

AMOUNTS = frozenset({"subtotal", "tax", "total", "amount_paid"})
DATES = frozenset({"date", "due_date"})
IDS = frozenset({"document_number", "invoice_number", "receipt_number"})


def naming(name: str) -> tuple[str, str, str, str]:
    """(resolution, note when filled, note when disagreeing, review reason when unconfirmed).
    The two first proposers keep the names stored results and the review screen already use."""
    if name == "llm":
        return "llm", "proposed_by_llm", "llm_disagrees", "llm_value_unconfirmed"
    if name == "tagger":
        return "model", "proposed_by_model", "model_disagrees", "model_value_unconfirmed"
    return name, f"proposed_by:{name}", f"disagrees:{name}", f"model_value_unconfirmed:{name}"


def agrees_note(name: str) -> str:
    """The note on a field whose value the proposer found too (ADR-0067). Not a review reason:
    a confidence feature (`calibration.model`), since a second reader agreeing is evidence."""
    return {"llm": "llm_agrees", "tagger": "model_agrees"}.get(name, f"agrees:{name}")


def review_reasons(notes: Sequence[str], confirmed: bool) -> list[str]:
    """The review reasons proposers' notes give a field (used by `extract._review`)."""
    reasons = []
    for note in notes:
        for name in ("llm", "tagger"):
            _, filled, disagrees, unconfirmed = naming(name)
            if note == filled and not confirmed:
                reasons.append(unconfirmed)
            if note == disagrees:
                reasons.append(disagrees)
        if note.startswith("proposed_by:") and not confirmed:
            reasons.append(naming(note.split(":", 1)[1])[3])
        if note.startswith("disagrees:"):
            reasons.append(note)
    return reasons


def value_of(name: str, tokens: Sequence[Token], date_order: str | None) -> object | None:
    """The value of field `name` printed by these words, by the rules' parsers; None if they do
    not parse."""
    text = " ".join(t.text for t in tokens)
    if name in AMOUNTS:
        parsed = parse_amount(text)
        return parsed.value if parsed is not None else None
    if name in DATES:
        parsed = parse_date(text, order_hint=date_order)
        return parsed.value if parsed is not None else None  # None when the order is unknown
    if name == "currency":
        word = normalize(text).strip("()[]")
        if word in CURRENCY_WORDS:
            return CURRENCY_WORDS[word]  # None for "$": which dollar is not printed
        parsed = parse_amount(text)
        return parsed.currency if parsed is not None else None
    if name in IDS:
        return text.strip(" :#.,") or None
    return text.strip(" :-") or None


def _lookup(name: str, text: str) -> object | None:
    """The model's text as the linker searches for it (an amount by value, a date by date)."""
    if name in AMOUNTS:
        parsed = parse_amount(text)
        return parsed.value if parsed is not None else None
    if name in DATES:
        parsed = parse_date(text)
        return parsed.readings[0] if parsed is not None and len(parsed.readings) == 1 else None
    return text.strip() or None


def grounded(p: Proposal, page: Page) -> tuple[tuple[Token, ...], object] | str:
    """The page words of a proposal and their parsed value, or why it was dropped."""
    if p.token_ids:
        if any(not 0 <= i < len(page.tokens) for i in p.token_ids):
            return "not_on_the_page"
        spans = [tuple(page.tokens[i] for i in p.token_ids)]
    else:
        target = _lookup(p.field, p.text)
        if target is None:
            return "not_on_the_page"
        spans = [g.tokens for g in ground(target, page.lines) if g.located]
    if not spans:
        return "not_on_the_page"
    for tokens in spans:
        value = value_of(p.field, tokens, page.date_order)
        if value is not None:
            return tokens, value
    return "not_parsed"


def run(
    fields: dict[str, Field], page: Page, proposer: Proposer, mode: str
) -> tuple[dict[str, Field], dict | None]:
    """One proposer over the fields: the fields after it, and its report (None if not asked)."""
    if not page.tokens or (mode == "fill" and proposer.only_for_gaps and not page.gaps):
        return fields, None
    try:
        answer: Answer = proposer.propose(page)
    except ProposerUnavailable as e:
        return fields, {"error": str(e)}
    resolution, filled, disagrees, _ = naming(proposer.name)
    out, used, agrees = dict(fields), {}, []
    for p in answer.proposals:
        f = fields.get(p.field)
        if f is None:
            continue
        found = grounded(p, page)
        if isinstance(found, str):
            used[p.field] = found
            continue
        tokens, value = found
        if f.value is not None and value == f.value:
            agrees.append(p.field)
            out[p.field] = replace(f, notes=(*f.notes, agrees_note(proposer.name)))
        if f.status in (Status.MISSING, Status.CONFLICT):
            out[p.field] = replace(
                f,
                value=value,
                status=Status.EXTRACTED,
                raw_text=" ".join(t.text for t in tokens),
                evidence=tuple(Evidence.of("value", t) for t in tokens),
                resolution=resolution,
                notes=(*f.notes, filled),
            )
            used[p.field] = "filled"
        elif mode == "check" and f.value is not None and value != f.value:
            out[p.field] = replace(f, notes=(*f.notes, disagrees))
            used[p.field] = "disagrees"
    return out, {**answer.info, "used": used, "agrees": sorted(agrees)}


Factory = Callable[[object], Proposer]  # settings -> proposer
REGISTRY: dict[str, Factory] = {}


def register(name: str, factory: Factory) -> None:
    """Make a proposer available by name: a new model is its adapter file plus this one call."""
    REGISTRY[name] = factory


def build(use: Use, settings) -> Proposer:
    from documind.proposers import llm, tagger  # noqa: F401  (they register themselves)

    if use.name not in REGISTRY:
        raise ValueError(f"unknown proposer {use.name!r}; known: {sorted(REGISTRY)}")
    return REGISTRY[use.name](settings)


def apply_all(
    fields: dict[str, Field], page: Page, uses: Sequence[Use], settings
) -> tuple[dict[str, Field], dict[str, dict]]:
    """Every configured proposer, in order: the fields after them and each one's report."""
    reports: dict[str, dict] = {}
    for use in uses:
        try:
            proposer = build(use, settings)
        except ProposerUnavailable as e:
            reports[use.name] = {"error": str(e)}
            continue
        fields, report = run(fields, page, proposer, use.mode)
        if report is not None:
            reports[use.name] = report
    return fields, reports
