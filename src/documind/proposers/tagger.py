"""The trained word tagger as a proposer (Phase 5, ADR-0047). The model and its tag aggregation
stay in `documind.models.tagger`; this adapter points at the tagged page words, which the core
parses again."""

from __future__ import annotations

from documind.proposers.apply import register
from documind.proposers.base import Answer, Page, Proposal, ProposerUnavailable


class TaggerProposer:
    name = "tagger"
    only_for_gaps = False  # cheap enough to run on every page

    def __init__(self, directory: str) -> None:
        self.directory = directory

    def propose(self, page: Page) -> Answer:
        from documind.models.tagger import load

        found = load(self.directory).propose(page.tokens, page.width, page.height, page.date_order)
        index = {id(t): k for k, t in enumerate(page.tokens)}
        proposals = tuple(
            Proposal(
                name,
                " ".join(t.text for t in p.tokens),
                tuple(index[id(t)] for t in p.tokens),
                p.probability,
            )
            for name, p in found.items()
        )
        return Answer(
            proposals,
            {
                "model": self.directory,
                "proposed": {k: str(p.value) for k, p in found.items()},
                "probability": {k: round(p.probability, 4) for k, p in found.items()},
            },
        )


def _build(settings) -> TaggerProposer:
    if not settings.tagger_path:
        raise ProposerUnavailable("no tagger directory (--tagger or DOCUMIND_TAGGER)")
    return TaggerProposer(settings.tagger_path)


register("tagger", _build)
