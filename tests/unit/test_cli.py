"""`python -m documind process` (Phase 1.2): golden output on generated PDFs, and a malformed-file
corpus that must be rejected cleanly, with a code, never a traceback."""

import io
import json

import numpy as np
import pytest
from PIL import Image

from documind import cli
from documind.ocr.tesseract import TesseractEngine
from documind.synth.invoice import make_invoice
from documind.synth.receipt import make_receipt


def run(tmp_path, capsys, data: bytes, name: str, *flags: str) -> tuple[int, dict]:
    path = tmp_path / name
    path.write_bytes(data)
    code = cli.main(["process", str(path), *flags])
    return code, json.loads(capsys.readouterr().out)


def image_pdf(gray: np.ndarray) -> bytes:
    """A scanned page: an image-only PDF with no text layer."""
    buffer = io.BytesIO()
    Image.fromarray(gray).save(buffer, format="PDF", resolution=200)
    return buffer.getvalue()


def png(gray: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(gray).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("seed", [100, 105])
def test_a_text_pdf_gives_the_golden_fields(tmp_path, capsys, seed: int) -> None:
    invoice = make_invoice(seed)
    code, out = run(tmp_path, capsys, invoice.pdf, "invoice.pdf", "--date-order", "DMY")
    truth = invoice.key_values
    fields = {name: f["value"] for name, f in out["fields"].items()}
    assert code == 0
    assert out["source"]["path"] == "text_layer" and out["source"]["pages_ignored"] == 0
    assert fields["supplier_name"] == truth["supplier"]
    assert fields["document_number"] == truth["invoice_number"]
    assert fields["currency"] == "EUR"
    assert fields["total"] == truth["total"].replace(",", "")
    assert out["decision"]["action"] == "accept"
    assert out["schema_id"] == "invoice/1.3.0"


def test_the_decision_is_in_the_json_not_the_exit_code(tmp_path, capsys) -> None:
    # Without a date order, the receipt's ambiguous date is a conflict: review, still exit 0.
    receipt = make_receipt(301)
    code, out = run(tmp_path, capsys, receipt.pdf, "r.pdf")
    assert code == 0
    assert out["decision"]["action"] in ("accept", "human_review")


MALFORMED = [
    (b"", "x.pdf", "empty_file"),
    (b"%PDF-1.4 broken", "x.pdf", "corrupt_pdf"),
    (make_invoice(100).pdf[:400], "truncated.pdf", "corrupt_pdf"),
    (b"hello, I am a text file", "x.txt", "unsupported_format"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "x.png", "corrupt_image"),
    (b"\xff\xd8\xff\xe0" + b"garbage" * 10, "x.jpg", "corrupt_image"),
    (b"GIF89a....", "x.gif", "unsupported_format"),
]


@pytest.mark.parametrize(("data", "name", "code"), MALFORMED)
def test_malformed_files_are_rejected_cleanly(tmp_path, capsys, data, name, code) -> None:
    exit_code, out = run(tmp_path, capsys, data, name)
    assert exit_code == cli.EXIT_REJECTED
    assert out["error"]["code"] == code


def test_a_missing_file_is_rejected(tmp_path, capsys) -> None:
    assert cli.main(["process", str(tmp_path / "nope.pdf")]) == cli.EXIT_REJECTED
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "not_found"


@pytest.mark.parametrize("kind", ["scan", "photo"])
def test_ocr_without_an_engine_says_so(tmp_path, capsys, monkeypatch, kind: str) -> None:
    monkeypatch.setattr(TesseractEngine, "autodetect", classmethod(lambda cls, **kw: None))
    gray = np.full((400, 300), 255, np.uint8)
    data, name = (image_pdf(gray), "scan.pdf") if kind == "scan" else (png(gray), "p.png")
    exit_code, out = run(tmp_path, capsys, data, name)
    assert exit_code == cli.EXIT_NO_ENGINE
    assert out["error"]["code"] == "ocr_engine_unavailable"


def test_a_text_pdf_never_starts_the_ocr_engine(tmp_path, capsys, monkeypatch) -> None:
    def fail(cls, **kw):
        raise AssertionError("OCR engine started for a text PDF")

    monkeypatch.setattr(TesseractEngine, "autodetect", classmethod(fail))
    code, _ = run(tmp_path, capsys, make_invoice(102).pdf, "i.pdf")
    assert code == 0


def test_out_writes_a_file(tmp_path, capsys) -> None:
    pdf = tmp_path / "i.pdf"
    pdf.write_bytes(make_invoice(103).pdf)
    out = tmp_path / "result" / "i.json"
    assert cli.main(["process", str(pdf), "--out", str(out)]) == 0
    assert capsys.readouterr().out == ""
    assert json.loads(out.read_text(encoding="utf-8"))["source"]["file"] == "i.pdf"
