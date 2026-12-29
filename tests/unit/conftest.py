"""Unit tests run without OCR engines: the text-layer trust check's OCR of value words is
replaced by a reader that confirms the text layer. Tests of the check itself replace it again."""

import pytest

from documind.pipeline import process


@pytest.fixture(autouse=True)
def _text_layer_reads_as_written(monkeypatch) -> None:
    monkeypatch.setattr(
        process, "_read_crops", lambda engine, crops, dpi=200: [[c.text] for c in crops]
    )
