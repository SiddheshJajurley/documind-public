"""Re-reading item amounts on photos (docs/ITEM_REREAD_DESIGN.md): readings are proposals, the
confirmed subtotal chooses, and nothing changes unless exactly one choice adds up. A scripted
engine stands in for Tesseract: each cell returns given texts, one per read mode."""

import datetime as dt
from decimal import Decimal

import numpy as np
import pytest

from documind.domain.geometry import BBox
from documind.extraction.extract import ExtractionSettings, extract_fields
from documind.extraction.tokens import Token
from documind.ocr.amount_reread import READS, as_amount, vote
from documind.ocr.base import OcrWord
from documind.ocr.readability import Action, ReadabilityReport
from documind.pipeline.reread_items import reread_items

DMY = ExtractionSettings(date_order="DMY", today=dt.date(2026, 12, 31))
W, H = 1000, 1400


class ScriptedEngine:
    """Cell i, read mode m -> script[i][m]. Counts calls."""

    name = "scripted"

    def __init__(self, script: list[list[str]]):
        self.script, self.calls = script, 0

    def version(self) -> str:
        return "scripted"

    def recognize_batch(self, images, psm, dpi, charset=None):
        mode = self.calls
        self.calls += 1
        assert len(images) == len(self.script)
        return [
            # A script shorter than READS: the remaining read modes return nothing.
            [OcrWord(texts[mode], 0.9, BBox(0, 0, 10, 10), 0)]
            if mode < len(texts) and texts[mode]
            else []
            for texts in self.script
        ]


def page(*lines):
    tokens = []
    for row, line in enumerate(lines):
        y = 40 + 40 * row
        for x, text in line:
            for word in text.split():
                width = 12 * len(word)
                tokens.append(
                    Token(f"t{len(tokens)}", word, BBox(x, y, x + width, y + 22), 1.0, "unanimous")
                )
                x += width + 10
    return tokens


def receipt(*items: tuple[str, str], subtotal: str, total: bool = True):
    """A tax-included receipt: TOTAL = SUBTOTAL and the VAT line confirm the subtotal."""
    tax = (Decimal(subtotal) * 20 / 120).quantize(Decimal("0.01"))
    lines = [[(20, "Receipt: 101"), (400, "Date: 14/10/2026")]]
    lines += [[(20, name), (600, amount)] for name, amount in items]
    lines += [[(20, "SUBTOTAL"), (600, subtotal)]]
    if total:
        lines += [[(20, "incl. VAT 20%"), (600, f"{tax}")], [(20, "TOTAL"), (600, subtotal)]]
    return page(*lines)


def run(tokens, script, readability=None):
    engine = ScriptedEngine(script)
    first = extract_fields(tokens, W, H, DMY, readability)
    gray = np.full((H, W), 255, np.uint8)
    return first, reread_items(gray, tokens, first, engine, 300, DMY, readability), engine


def same(text: str) -> list[str]:
    return [text] * len(READS)


def test_amounts_need_two_decimals_and_a_colon_is_a_point() -> None:
    assert as_amount("12:17") == Decimal("12.17")
    assert as_amount("1,234.50") == Decimal("1234.50")
    assert as_amount("477") is None and as_amount("S.2k") is None and as_amount("4.7") is None


def test_a_vote_needs_two_readings_and_no_tie() -> None:
    assert vote(["4.77", "x", "4.77", ""], None) == (Decimal("4.77"), 2)
    assert vote(["4.77", "x", "", ""], None)[0] is None
    assert vote(["5.37", "5.57", "5.37", "5.57"], None)[0] is None  # a tie decides nothing
    # The original "477" lost only its decimal point: it backs the one "4.77".
    assert vote(["4.77", "477", "", ""], "477") == (Decimal("4.77"), 2)


def test_a_lost_decimal_point_is_restored_when_the_items_then_add_up() -> None:
    tokens = receipt(("Bananas", "2.00"), ("Rice", "477"), ("Bread", "3.00"), subtotal="9.77")
    first, x, _ = run(tokens, [same("2.00"), ["4.77", "477", "4.77", "4.77"], same("3.00")])
    assert first.line_items_status == "unverified"
    assert x.line_items_status == "verified"
    assert x.item_reread.outcome == "primaries_sum"
    rice = x.line_items[1]
    assert rice.amount == Decimal("4.77") and "amount_reread" in rice.notes
    # The only reason left is the OCR'd receipt number, always reviewed (ADR-0026), besides
    # low_field_confidence: OCR'd receipts have no proven confidence bar yet (ADR-0062).
    reasons = tuple(r for r in x.decision.reasons if not r.endswith(":low_field_confidence"))
    assert reasons == ("document_number:ocr_document_number_unchecked",), x.decision


def test_the_confirmed_subtotal_chooses_between_two_readings() -> None:
    # The page read "5.37"; the re-reads say "5.57"; only 5.57 adds up to the subtotal.
    tokens = receipt(("Soap", "5.37"), ("Bread", "2.00"), subtotal="7.57")
    _, x, _ = run(tokens, [["5.57", "5.57", "5.37", "5.57"], same("2.00")])
    assert x.item_reread.outcome == "chosen_by_sum"
    assert x.line_items[0].amount == Decimal("5.57")
    assert "amount_chosen_by_sum" in x.line_items[0].notes
    assert x.line_items_status == "verified"


def test_two_choices_that_both_add_up_change_nothing() -> None:
    tokens = receipt(("Soap", "5.37"), ("Milk", "2.20"), subtotal="7.77")
    # Either soap 5.57 + milk 2.20, or soap 5.37 + milk 2.40: ambiguous.
    first, x, _ = run(tokens, [same("5.57"), same("2.40")])
    assert x.item_reread.outcome == "ambiguous"
    assert x.line_items == first.line_items and x.line_items_status == "unverified"


def test_an_unconfirmed_subtotal_cannot_choose() -> None:
    tokens = receipt(("Soap", "5.37"), ("Bread", "2.00"), subtotal="7.57", total=False)
    first, x, _ = run(tokens, [same("5.57"), same("2.00")])
    assert x.item_reread.outcome == "subtotal_unconfirmed"
    assert x.line_items == first.line_items


def test_a_reading_nothing_supports_is_not_used() -> None:
    tokens = receipt(("Bananas", "2.00"), ("Soap", "S.2k"), ("Bread", "3.00"), subtotal="10.21")
    # No two reads of the soap cell agree, so there is no vote and nothing to choose.
    _, x, _ = run(tokens, [same("2.00"), ["5.21", "", "8.21", ""], same("3.00")])
    assert x.item_reread.outcome == "no_fit"
    assert x.line_items_status == "unverified"


@pytest.mark.parametrize("retake", [False, True])
def test_verified_items_and_retakes_are_never_reread(retake: bool) -> None:
    if retake:
        tokens = receipt(("Rice", "477"), subtotal="4.77")
        readability = ReadabilityReport(Action.RETAKE_PHOTO, ("blur",), 6.0, 0, 0, ())
    else:
        tokens = receipt(("Rice", "4.77"), subtotal="4.77")
        readability = None
    first, x, engine = run(tokens, [same("9.99")], readability)
    assert engine.calls == 0 and x is first


def test_a_retake_only_for_unreadable_numbers_is_reread_and_softened() -> None:
    # Photo rcp-photo-1100: sharp, but faint amounts read as letters, so "numbers_unreadable".
    tokens = receipt(("Bananas", "2.00"), ("Rice", "477"), ("Bread", "3.00"), subtotal="9.77")
    retake = ReadabilityReport(Action.RETAKE_PHOTO, ("numbers_unreadable",), 18.0, 9, 5, ())
    first, x, engine = run(tokens, [same("2.00"), same("4.77"), same("3.00")], retake)
    assert first.decision.action == "retake_photo" and engine.calls > 0
    assert x.line_items_status == "verified"
    assert x.decision.action == "human_review"  # softened, never accepted
    assert "numbers_unreadable_but_confirmed_by_reread" in x.decision.reasons


def test_a_retake_for_the_photo_itself_is_never_reread() -> None:
    tokens = receipt(("Bananas", "2.00"), ("Rice", "477"), ("Bread", "3.00"), subtotal="9.77")
    small = ReadabilityReport(Action.RETAKE_PHOTO, ("insufficient_resolution",), 6.0, 9, 5, ())
    first, x, engine = run(tokens, [same("2.00"), same("4.77"), same("3.00")], small)
    assert engine.calls == 0 and x is first
