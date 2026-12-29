"""Part A (ADR-0052): every proposer goes through one core that grounds its answers on the page,
parses them with the rules' parsers, and never lets them vouch for themselves. A scripted fake
model tries to break each rule."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from documind.extraction.extract import ExtractionSettings, proposer_uses
from documind.pipeline.process import process_bytes
from documind.proposers import apply as core
from documind.proposers.base import Answer, Proposal, ProposerUnavailable, Use, parse_uses
from documind.synth.invoice import make_invoice
from documind.synth.invoice_unseen import make_unseen_invoice

# The rules miss the supplier, number, dates and subtotal of this invoice; they read the tax
# (986.64), the total (5,919.82) and the currency.
UNSEEN = make_unseen_invoice(5000)
SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


class Fake:
    """A model that answers from a script: field -> text, or field -> (text, word to point at)."""

    def __init__(self, name: str, script: dict, only_for_gaps: bool = False) -> None:
        self.name, self.script, self.only_for_gaps = name, script, only_for_gaps
        self.calls = 0

    def propose(self, page):
        self.calls += 1
        proposals = []
        for name, answer in self.script.items():
            if isinstance(answer, tuple):
                text, word = answer
                ids = tuple(k for k, t in enumerate(page.tokens) if t.text == word)[:1]
                proposals.append(Proposal(name, text, ids, 0.9))
            else:
                proposals.append(Proposal(name, answer))
        return Answer(tuple(proposals), {"model": self.name})


@pytest.fixture
def fakes(monkeypatch):
    from documind.proposers import llm, tagger  # noqa: F401 - registered first, so a fake
    # named "tagger" replaces the real one instead of being replaced when build() imports it

    made = {}

    def add(name: str, script: dict, only_for_gaps: bool = False) -> Fake:
        made[name] = Fake(name, script, only_for_gaps)
        monkeypatch.setitem(core.REGISTRY, name, lambda settings: made[name])
        return made[name]

    return add


def run(pdf: bytes, *uses: str):
    settings = replace(SETTINGS, proposers=uses)
    return process_bytes(pdf, settings, None, verify_text_layer=False).extraction


def test_a_value_not_on_the_page_is_dropped(fakes) -> None:
    fakes("fake", {"subtotal": "1.23", "document_number": "INV-0000-9999"})
    x = run(UNSEEN.pdf, "fake:fill")
    assert x.fields["subtotal"].value is None and x.fields["document_number"].value is None
    assert x.proposers["fake"]["used"] == {
        "subtotal": "not_on_the_page",
        "document_number": "not_on_the_page",
    }


def test_the_value_comes_from_the_page_words_not_from_the_model(fakes) -> None:
    # The model points at the printed subtotal but claims another figure: the words win.
    fakes("fake", {"subtotal": ("99999.99", "4,933.18")})
    x = run(UNSEEN.pdf, "fake:fill")
    assert x.fields["subtotal"].value == Decimal("4933.18")
    assert x.fields["subtotal"].raw_text == "4,933.18"
    assert [e.text for e in x.fields["subtotal"].evidence] == ["4,933.18"]


def test_a_text_answer_is_found_on_the_page_and_parsed_there(fakes) -> None:
    fakes("fake", {"date": UNSEEN.gold["date"], "document_number": UNSEEN.gold["document_number"]})
    x = run(UNSEEN.pdf, "fake:fill")
    assert str(x.fields["date"].value) == UNSEEN.gold["date"]
    assert x.fields["date"].raw_text != UNSEEN.gold["date"]  # the printed form, not ISO
    assert x.fields["document_number"].value == UNSEEN.gold["document_number"]


def test_fill_never_overwrites_a_value_the_rules_found(fakes) -> None:
    fakes("fake", {"tax": "4,933.18"})  # printed, but it is the subtotal
    x = run(UNSEEN.pdf, "fake:fill")
    assert x.fields["tax"].value == Decimal("986.64")
    assert "tax" not in x.proposers["fake"]["used"]


def test_a_filled_value_is_reviewed_unless_arithmetic_confirms_it(fakes) -> None:
    fakes("fake", {"subtotal": "4,933.18", "document_number": UNSEEN.gold["document_number"]})
    x = run(UNSEEN.pdf, "fake:fill")
    assert "proposed_by:fake" in x.fields["subtotal"].notes
    # subtotal + tax = total confirms the subtotal; nothing confirms the number.
    assert "model_value_unconfirmed:fake" not in x.fields["subtotal"].review_reasons
    assert "model_value_unconfirmed:fake" in x.fields["document_number"].review_reasons
    assert x.decision.action == "human_review"


def test_in_check_mode_a_disagreement_is_a_review_reason(fakes) -> None:
    invoice = make_invoice(1000)
    fakes("fake", {"total": invoice.key_values["subtotal"]})  # on the page, not the total
    x = run(invoice.pdf, "fake:check")
    assert "disagrees:fake" in x.fields["total"].review_reasons
    assert x.proposers["fake"]["used"] == {"total": "disagrees"}
    assert x.decision.action == "human_review"


def test_agreement_with_the_rules_is_recorded(fakes) -> None:
    fakes("fake", {"tax": "986.64", "total": "5,919.82", "subtotal": "4,933.18"})
    x = run(UNSEEN.pdf, "fake:check")
    assert x.proposers["fake"]["agrees"] == ["tax", "total"]
    # ADR-0067: the agreeing fields carry a note; it is evidence, never a review reason.
    assert "agrees:fake" in x.fields["total"].notes
    assert "agrees:fake" not in x.fields["subtotal"].notes
    assert not any("agrees" in r for r in x.fields["total"].review_reasons)


def test_the_taggers_agreement_reaches_the_confidence_features(fakes) -> None:
    # End to end (ADR-0067): a model registered as the tagger agrees on the total and tax.
    fakes("tagger", {"tax": "986.64", "total": "5,919.82"})
    x = run(UNSEEN.pdf, "tagger:check")
    assert "model_agrees" in x.fields["total"].notes
    assert x.confidence_features["total"]["model:agrees"] == 1.0
    others = {n: f["model:agrees"] for n, f in x.confidence_features.items()}
    assert others.pop("total") == others.pop("tax") == 1.0
    assert others and set(others.values()) == {0.0}


def test_the_tagger_agreeing_or_disagreeing_is_a_confidence_feature() -> None:
    from documind.calibration.model import field_features
    from documind.extraction.model import Field, Status

    assert core.agrees_note("tagger") == "model_agrees"
    assert core.agrees_note("llm") == "llm_agrees"

    def features(*notes):
        f = Field("total", Decimal("5.00"), Status.EXTRACTED, "5.00", (), notes=notes)
        return field_features(f, {})

    assert features("model_agrees")["model:agrees"] == 1.0
    assert features("model_disagrees")["model:disagrees"] == 1.0
    assert features("proposed_by_model")["model:filled"] == 1.0
    assert features()["model:agrees"] == features()["model:disagrees"] == 0.0


def test_proposers_run_in_order_and_the_second_only_checks(fakes) -> None:
    fakes("first", {"subtotal": "4,933.18"})
    fakes("second", {"subtotal": "986.64"})  # printed, but the tax
    x = run(UNSEEN.pdf, "first:fill", "second:check")
    assert x.fields["subtotal"].value == Decimal("4933.18")
    assert x.proposers["first"]["used"] == {"subtotal": "filled"}
    assert x.proposers["second"]["used"] == {"subtotal": "disagrees"}
    assert "disagrees:second" in x.fields["subtotal"].review_reasons


def test_an_expensive_proposer_is_not_asked_when_nothing_is_missing(fakes) -> None:
    fake = fakes("fake", {}, only_for_gaps=True)
    x = run(make_invoice(1000).pdf, "fake:fill")
    assert fake.calls == 0 and x.proposers is None and x.decision.action == "accept"


def test_an_unavailable_proposer_leaves_the_rules_to_decide(monkeypatch) -> None:
    def down(settings):
        raise ProposerUnavailable("server down")

    monkeypatch.setitem(core.REGISTRY, "fake", down)
    x = run(UNSEEN.pdf, "fake:fill")
    assert x.proposers == {"fake": {"error": "server down"}}
    assert x.fields["subtotal"].value is None


def test_an_unknown_proposer_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="unknown proposer"):
        run(UNSEEN.pdf, "nonesuch:fill")


def test_proposer_settings_are_checked_when_made() -> None:
    assert parse_uses(["tagger:fill,llm:check", "x"]) == (
        Use("tagger", "fill"),
        Use("llm", "check"),
        Use("x", "fill"),
    )
    with pytest.raises(ValueError):
        ExtractionSettings(proposers=("llm:maybe",))
    with pytest.raises(ValueError):
        parse_uses(["llm", "llm:check"])


def test_the_older_settings_still_work() -> None:
    old = ExtractionSettings(llm_mode="fill", tagger_path="model", tagger_mode="check")
    assert proposer_uses(old) == (Use("llm", "fill"), Use("tagger", "check"))
    assert proposer_uses(ExtractionSettings(tagger_mode="fill")) == ()  # no directory: off
    both = replace(old, proposers=("tagger:fill",))
    assert proposer_uses(both) == (Use("tagger", "fill"), Use("llm", "fill"))
