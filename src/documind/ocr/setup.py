"""Which OCR engines read a page, by name. No engine is imported here: the API names the setup in
the fingerprint without ever running it (ADR-0076)."""

from __future__ import annotations

import os

OCR_SETUPS = ("tesseract", "rapid", "tesseract+rapid")
# The default since E25: Tesseract's views plus RapidOCR as a voter (field F1 0.961 -> 0.979 on
# 104 documents, with no safety regression). Without RapidOCR installed, Tesseract alone.
DEFAULT_OCR = "tesseract+rapid"
DEFAULT_VOTER_WEIGHT = 2.0  # RapidOCR's vote against 1 per Tesseract view; E25: 2 = 3 > 1


def ocr_setup_id(choice: str | None = None) -> str:
    """The OCR setup DOCUMIND_OCR and DOCUMIND_OCR_VOTER_WEIGHT select, e.g. "tesseract+rapid-w2":
    part of the settings hash, so a new setup reads a stored file again."""
    choice = choice or os.environ.get("DOCUMIND_OCR", DEFAULT_OCR)
    if "+" not in choice:
        return choice
    weight = float(os.environ.get("DOCUMIND_OCR_VOTER_WEIGHT", DEFAULT_VOTER_WEIGHT))
    return f"{choice}-w{weight:g}"
