"""The extraction settings, on their own: the API needs them (configuration, the fingerprint) but
reads no documents, so importing them must not load the OCR and image code (ADR-0076)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from documind.proposers.base import Use, parse_uses
from documind.validation.rules import REQUIRED


@dataclass(frozen=True)
class ExtractionSettings:
    date_order: str | None = None  # "DMY" or "MDY": the deployment's configured order
    # "." or ",": the document's decimal mark when it is known; "none": the currency has no
    # cents (rupiah, yen), so dots and commas only group thousands (ADR-0046).
    decimal_hint: str | None = None
    # Printed amounts must agree exactly; a bill that prints a round-off line may need more
    # (FIN-06). Not 0.01 by default: that let a 1-cent misread pass as verified (E21).
    tolerance: Decimal = Decimal("0")
    required: tuple[str, ...] = REQUIRED  # missing or conflict -> review (ADR-0027)
    min_agreement: float = 0.75
    # Text no rule can confirm (supplier name, document number): every OCR view must agree.
    # bench-v0 dev: "Biuebird" for "Bluebird" was accepted at agreement 0.8.
    min_agreement_unconfirmable: float = 1.0
    # A document number read by OCR always goes to review until a per-supplier check exists
    # (ADR-0026): in bench-v0 dev every view read "INV-2026-5857" as "INV-2026-58457".
    review_ocr_document_number: bool = True
    line_items_required: bool = True  # unverified line items send the document to review (ADR-0025)
    # The small local LLM (Stage 3.4, docs/PHASE3_DESIGN.md): "off"; "fill" asks it only when a
    # field is missing or in conflict; "check" always asks, and a disagreement with the rules is
    # a review reason. Its values must be found on the page and never confirm themselves.
    llm_mode: str = "off"
    # Phase 5 (docs/PHASE5_KIT.md, ADR-0047): a trained word tagger (LiLT) in this directory, and
    # how it is used: "off", "fill" (gaps only, like the LLM) or "check" (disagreement = review).
    tagger_path: str | None = None
    tagger_mode: str = "off"
    # Part A (ADR-0052): proposers in order, "name:mode" ("tagger:fill", "llm:check"). llm_mode
    # and tagger_mode above are kept and added to this list (`proposer_uses`).
    proposers: tuple[str, ...] = ()
    # Stage 4.2 (ADR-0037): a field whose calibrated confidence is below this goes to review
    # (`low_field_confidence`). Chosen on dev (cross-validated, 1,133 fields) as the lowest
    # threshold with at most 0.5% wrong among the fields kept: 0.925 keeps 97.5%, 0.45% wrong.
    min_field_confidence: float | None = 0.925
    today: dt.date | None = None  # for tests; defaults to the real date

    def __post_init__(self) -> None:
        parse_uses(self.proposers)  # a mistyped "name:mode" fails at start-up, not per page


def proposer_uses(settings: ExtractionSettings) -> tuple[Use, ...]:
    """The configured proposers in order: `settings.proposers`, then the older `llm_mode` and
    `tagger_mode` settings for a proposer not listed there (the LLM before the tagger, as before
    ADR-0052)."""
    uses = list(parse_uses(settings.proposers))
    named = {u.name for u in uses}
    if settings.llm_mode != "off" and "llm" not in named:
        uses.append(Use("llm", settings.llm_mode))
    if settings.tagger_mode != "off" and settings.tagger_path and "tagger" not in named:
        uses.append(Use("tagger", settings.tagger_mode))
    return tuple(uses)
