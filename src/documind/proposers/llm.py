"""The small local LLM as a proposer (Stage 3.4, ADR-0032). The prompt, the per-page answer schema
and the server call stay in `documind.llm`; this adapter only turns its answer into proposals.
Its typed values are offered as text and parsed again from the page words by the core."""

from __future__ import annotations

from documind.proposers.apply import register
from documind.proposers.base import Answer, Page, Proposal, ProposerUnavailable


class LlmProposer:
    name = "llm"
    only_for_gaps = True  # a call takes seconds: in fill mode, only when the rules left a gap

    def propose(self, page: Page) -> Answer:
        from documind.llm import propose as llm_propose
        from documind.llm.client import LlmClient, LlmUnavailable

        client = LlmClient.from_env()
        if client is None:
            raise ProposerUnavailable("DOCUMIND_LLM_URL is not set")
        try:
            answer = llm_propose.propose(page.lines, client)
        except LlmUnavailable as e:
            raise ProposerUnavailable(str(e)) from e
        proposals = tuple(
            Proposal(name, str(value)) for name, value in answer.values.items() if value is not None
        )
        return Answer(
            proposals,
            {
                "model": answer.model,
                "seconds": answer.seconds,
                "prompt_tokens": answer.prompt_tokens,
                "completion_tokens": answer.completion_tokens,
                "proposed": {k: None if v is None else str(v) for k, v in answer.values.items()},
                "gaps": list(page.gaps),
            },
        )


register("llm", lambda settings: LlmProposer())
