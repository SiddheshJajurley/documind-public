"""The contract a model implements to propose field values (ADR-0052).

A model answers one question: "on this page, which words are field X?" It may also say what it
read (`text`) and how sure it is (`score`). It never hands in a typed value: the core
(`proposers.apply`) finds the words on the page and parses them with the rules' parsers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:  # the settings import this module: no OCR or PDF code behind them (ADR-0076)
    import numpy as np

    from documind.extraction.tokens import Line, Token

MODES = ("fill", "check")


@dataclass(frozen=True)
class Page:
    """What a model may look at."""

    tokens: tuple[Token, ...]  # words with boxes and OCR agreement (or the exact text layer)
    lines: tuple[Line, ...]
    width: float
    height: float
    kind: str  # invoice, receipt, credit_note...
    date_order: str | None  # DMY | MDY, proven by the page or configured
    gaps: tuple[str, ...]  # fields the rules left missing (and expected) or in conflict
    image: np.ndarray | None = None  # for vision models; None when not available


@dataclass(frozen=True)
class Proposal:
    field: str
    text: str  # the answer as printed, or as the model read it
    token_ids: tuple[int, ...] = ()  # indexes into Page.tokens, when the model knows them
    score: float | None = None  # the model's own confidence, when it has one


@dataclass(frozen=True)
class Answer:
    proposals: tuple[Proposal, ...]
    info: dict = field(default_factory=dict)  # what the model reports about itself (model, time)


class ProposerUnavailable(Exception):
    """The model cannot answer now (no server, server down): the rules alone decide."""


class Proposer(Protocol):
    name: str  # "llm", "tagger", "qwen-vision"...
    # Asking costs seconds (an LLM): in fill mode, ask only when the rules left a gap.
    only_for_gaps: bool

    def propose(self, page: Page) -> Answer: ...


@dataclass(frozen=True)
class Use:
    """One configured proposer: its name and its mode ("fill" or "check")."""

    name: str
    mode: str


def parse_uses(specs: tuple[str, ...] | list[str]) -> tuple[Use, ...]:
    """ "tagger:fill,llm:check" or ["tagger:fill", "llm"] (fill by default) -> Uses, in order."""
    uses: list[Use] = []
    for spec in (s.strip() for item in specs for s in item.split(",")):
        if not spec:
            continue
        name, _, mode = spec.partition(":")
        mode = mode or "fill"
        if mode not in MODES:
            raise ValueError(f"proposer {name!r}: mode {mode!r} is not one of {MODES}")
        if any(u.name == name for u in uses):
            raise ValueError(f"proposer {name!r} is listed twice")
        uses.append(Use(name, mode))
    return tuple(uses)
