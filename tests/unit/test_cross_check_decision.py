"""Remediation R-04 (audit F-03): reasons found after extraction (the text-layer check) can only
make the decision stricter. The original decision was made with the pages' readability verdict,
which the extraction does not keep; re-deciding from the fields alone dropped it, so a mixed PDF
(a text page and an unreadable scanned page) could go from retake or review to accept."""

import datetime as dt

import pytest

from documind.extraction.extract import ExtractionSettings, extract_fields, with_review
from documind.extraction.tokens import tokens_from_text_layer
from documind.ocr.readability import Action, ReadabilityReport
from documind.pdf.text_layer import read_pdf_page
from documind.synth.invoice import make_invoice

SETTINGS = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))


def extraction(readability: ReadabilityReport | None = None):
    gray, words = read_pdf_page(make_invoice(3000).pdf, 0, 200)
    h, w = gray.shape
    return extract_fields(tuple(tokens_from_text_layer(words, w, h)), w, h, SETTINGS, readability)


def report(action: Action, *reasons: str) -> ReadabilityReport:
    return ReadabilityReport(action, reasons, 10.0, 0, 0, ())


def test_a_clean_text_layer_is_accepted_and_stays_accepted() -> None:
    x = extraction()
    assert x.decision.action == "accept"
    assert with_review(x, {}).decision.action == "accept"


def test_a_retake_stays_a_retake_when_the_check_finds_nothing() -> None:
    x = extraction(report(Action.RETAKE_PHOTO, "text_too_small"))
    assert x.decision.action == "retake_photo"
    after = with_review(x, {})
    assert after.decision.action == "retake_photo"
    assert after.decision.reasons == x.decision.reasons


def test_a_page_level_review_reason_survives_the_check() -> None:
    x = extraction(report(Action.HUMAN_REVIEW, "several_receipts"))
    assert x.decision.action == "human_review"
    after = with_review(x, {})
    assert after.decision.action == "human_review"
    assert "several_receipts" in after.decision.reasons


@pytest.mark.parametrize(
    "readability",
    [None, report(Action.HUMAN_REVIEW, "unread_marks"), report(Action.RETAKE_PHOTO, "blurry")],
)
def test_a_mismatch_found_by_the_check_always_reaches_a_person(readability) -> None:
    x = extraction(readability)
    after = with_review(x, {"total": ("text_layer_mismatch",)})
    assert after.decision.action == "human_review"
    assert "total:text_layer_mismatch" in after.decision.reasons
    assert set(x.decision.reasons) <= set(after.decision.reasons)  # nothing original is lost


def test_a_document_level_reason_on_a_retake_goes_to_review_with_every_reason() -> None:
    """As before: a file with more documents than expected goes to a person."""
    x = extraction(report(Action.RETAKE_PHOTO, "text_too_small"))
    after = with_review(x, {}, ("more_documents_in_file",))
    assert after.decision.action == "human_review"
    assert {"more_documents_in_file", "text_too_small"} <= set(after.decision.reasons)
