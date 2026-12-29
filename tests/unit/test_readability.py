from documind.domain.geometry import BBox
from documind.ocr.consensus import ConsensusWord, Reading
from documind.ocr.readability import Action, ReadabilityPolicy, assess_readability


def cw(
    text: str, agreement: float = 1.0, method: str = "unanimous", seen: float = 1.0
) -> ConsensusWord:
    return ConsensusWord(
        text=text,
        box=BBox(0, 0, 10, 10),
        method=method,
        support=2,
        n_views=2,
        agreement=agreement,
        engine_confidence=0.9,
        granularity="word",
        readings=(Reading(text, ("a", "b"), 1.8),),
        seen_agreement=seen,
    )


GOOD = [cw("TOTAL"), cw("12.49"), cw("3.10"), cw("01/02/2026"), cw("Milk")]


def test_a_clear_page_is_accepted() -> None:
    report = assess_readability(20.0, GOOD)
    assert (report.action, report.reasons) == (Action.ACCEPT, ())
    assert report.numeric_words == 3


def test_too_little_captured_detail_asks_for_a_new_photo_even_if_text_was_read() -> None:
    report = assess_readability(6.0, GOOD)
    assert (report.action, report.reasons) == (Action.RETAKE_PHOTO, ("insufficient_resolution",))


def test_a_cut_off_document_is_never_accepted() -> None:
    report = assess_readability(20.0, GOOD, document_cut_off=True)
    assert report.action == Action.RETAKE_PHOTO and report.reasons == ("document_cut_off",)


def test_one_uncertain_number_asks_a_person_to_check_it() -> None:
    words = [*GOOD, cw("1,476.00", method="character_vote", agreement=0.6)]
    report = assess_readability(20.0, words)
    assert (report.action, report.reasons) == (Action.HUMAN_REVIEW, ("uncertain_numbers",))
    assert report.uncertain_numeric_words == 1


def test_numbers_the_views_that_read_them_disagree_on_mean_the_image_is_the_problem() -> None:
    words = [cw("12.49", 0.5, seen=0.5), cw("3.1O", 0.4, seen=0.4), cw("01/02/2026", seen=0.9)]
    report = assess_readability(20.0, words)
    assert (report.action, report.reasons) == (Action.RETAKE_PHOTO, ("numbers_unreadable",))


def test_numbers_some_views_missed_are_not_unreadable() -> None:
    # Low agreement because most views saw nothing there; the views that read them agree
    # (ADR-0059: on real photos this is most "uncertain" numbers, and they are mostly right).
    words = [cw("12.49", 0.3, "unanimous"), cw("3.10", 0.3, "unanimous"), cw("01/02/2026", 0.3)]
    report = assess_readability(20.0, words)
    assert report.action == Action.HUMAN_REVIEW and "numbers_unreadable" not in report.reasons


def test_marginal_resolution_is_reviewed() -> None:
    report = assess_readability(9.5, GOOD)
    assert report.action == Action.HUMAN_REVIEW and "marginal_resolution" in report.reasons


def test_no_text_or_no_numbers_cannot_be_accepted() -> None:
    assert assess_readability(None, []).reasons == ("no_text_found",)
    assert assess_readability(20.0, [cw("Milk")]).reasons == ("no_numbers_found",)


def test_many_unreadable_marks_ask_for_review() -> None:
    report = assess_readability(20.0, GOOD, unreadable_marks=5)
    assert report.action == Action.HUMAN_REVIEW and "unread_marks" in report.reasons


def test_flags_found_before_ocr_force_review() -> None:
    report = assess_readability(20.0, GOOD, review_flags=("multiple_documents",))
    assert (report.action, report.reasons) == (Action.HUMAN_REVIEW, ("multiple_documents",))


def test_policy_thresholds_are_configurable() -> None:
    lenient = ReadabilityPolicy(min_text_height_px=4.0, review_text_height_px=5.0)
    assert assess_readability(6.0, GOOD, lenient).action == Action.ACCEPT
