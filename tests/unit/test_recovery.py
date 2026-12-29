"""Unread-ink recovery with a fake engine, so every reading is chosen by the test."""

import cv2
import numpy as np

from documind.domain.geometry import BBox
from documind.ocr.base import OcrWord
from documind.ocr.consensus import ConsensusWord, Reading
from documind.ocr.recovery import MAX_REGIONS, find_unread_ink, recover_unread


class FakeEngine:
    """Returns, for every crop, the text the test scripted for that page segmentation mode."""

    name = "fake"

    def __init__(self, text_by_psm: dict[int, str], confidence: float = 0.9) -> None:
        self.text_by_psm = text_by_psm
        self.confidence = confidence
        self.calls = 0

    def version(self) -> str:
        return "fake 1.0"

    def recognize_batch(self, images, psm, dpi, charset=None):
        self.calls += 1
        text = self.text_by_psm.get(psm, "")
        return [
            [OcrWord(text, self.confidence, BBox(0, 0, im.shape[1], im.shape[0]), 0)]
            if text
            else []
            for im in images
        ]


def page_with_two_marks() -> np.ndarray:
    page = np.full((300, 600), 255, np.uint8)
    cv2.putText(page, "TOTAL", (40, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
    cv2.putText(page, "4", (400, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
    return page


def consensus_word(text: str, box: BBox) -> ConsensusWord:
    return ConsensusWord(
        text, box, "unanimous", 2, 2, 1.0, 0.9, "word", (Reading(text, ("a",), 1.8),)
    )


READ_TOTAL = [consensus_word("TOTAL", BBox(38, 75, 150, 102))]


def test_ink_that_no_word_covers_is_found() -> None:
    regions = find_unread_ink(page_with_two_marks(), READ_TOTAL, text_height_px=22.0)
    assert len(regions) == 1
    assert regions[0].x0 > 380  # the lone "4", not the word that was already read


def test_agreeing_readings_recover_the_mark() -> None:
    engine = FakeEngine({8: "4", 7: "4"})
    result = recover_unread(page_with_two_marks(), READ_TOTAL, engine, 22.0, dpi=200)
    [word] = result.recovered
    assert (word.text, word.method, word.support, word.agreement) == ("4", "recovered", 3, 1.0)
    assert result.unreadable == []


def test_two_of_three_is_recovered_but_stays_below_the_certainty_bar() -> None:
    engine = FakeEngine({8: "4", 7: "A"})  # both mode-8 reads say "4", the line read says "A"
    [word] = recover_unread(page_with_two_marks(), READ_TOTAL, engine, 22.0, dpi=200).recovered
    assert word.text == "4" and word.agreement < 0.75


def test_disagreement_or_low_confidence_leaves_the_mark_unreadable() -> None:
    disagree = recover_unread(
        page_with_two_marks(), READ_TOTAL, FakeEngine({8: "", 7: "4"}), 22.0, 200
    )
    assert disagree.recovered == [] and len(disagree.unreadable) == 1
    unsure = FakeEngine({8: "4", 7: "4"}, confidence=0.3)
    assert recover_unread(page_with_two_marks(), READ_TOTAL, unsure, 22.0, 200).recovered == []


def test_a_badly_read_page_is_not_re_read_mark_by_mark() -> None:
    page = np.full((900, 900), 255, np.uint8)
    for row in range(8):
        for col in range(5):
            cv2.putText(
                page, "8", (40 + col * 160, 80 + row * 100), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2
            )
    engine = FakeEngine({8: "8", 7: "8"})
    result = recover_unread(page, [], engine, 22.0, dpi=200)
    assert len(result.unreadable) > MAX_REGIONS and result.recovered == []
    assert engine.calls == 0  # skipped: reported for review instead of 40 separate re-reads
