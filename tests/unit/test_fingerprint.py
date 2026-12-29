"""ADR-0069: the extraction fingerprint changes exactly when the output can."""

import json
import os
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from documind import fingerprint as fp
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings

SETTINGS = ExtractionSettings(date_order="DMY")


@pytest.fixture(autouse=True)
def fixed_ocr(monkeypatch):
    """OCR versions without starting an engine (each test changes them on purpose)."""
    monkeypatch.setattr(fp, "tesseract_identity", lambda: {"tesseract": "tesseract 5.5.0"})
    monkeypatch.delenv("DOCUMIND_LLM_URL", raising=False)


def sha(settings=SETTINGS, reread=True, ocr="tesseract+rapid-w2") -> str:
    return fp.fingerprint_sha256(fp.fingerprint(settings, reread, ocr))


def tagger_dir(root: Path, weights: bytes = b"weights-1") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "model.onnx").write_bytes(weights)
    (root / "tokenizer.json").write_text('{"vocab": 1}')
    (root / "documind_tagger.json").write_text('{"labels": ["O", "TOTAL"]}')
    return root


def with_tagger(path: Path) -> ExtractionSettings:
    return replace(SETTINGS, tagger_path=str(path), tagger_mode="fill")


def test_the_same_setup_gives_the_same_fingerprint() -> None:
    assert sha() == sha()
    assert fp.fingerprint(SETTINGS, True, "tesseract+rapid-w2")["version"] == 3


def test_new_tagger_weights_in_the_same_folder_change_it(tmp_path) -> None:
    folder = tagger_dir(tmp_path / "lilt")
    before = sha(with_tagger(folder))
    (folder / "model.onnx").write_bytes(b"weights-2, retrained")
    assert sha(with_tagger(folder)) != before


def test_a_new_tokenizer_changes_it(tmp_path) -> None:
    folder = tagger_dir(tmp_path / "lilt")
    before = sha(with_tagger(folder))
    (folder / "tokenizer.json").write_text('{"vocab": 2}')
    assert sha(with_tagger(folder)) != before


def test_moving_the_same_tagger_to_another_folder_does_not(tmp_path) -> None:
    here = sha(with_tagger(tagger_dir(tmp_path / "a")))
    there = sha(with_tagger(tagger_dir(tmp_path / "somewhere" / "else")))
    assert here == there


def test_a_tagger_path_that_is_not_used_does_not_count(tmp_path) -> None:
    unused = replace(SETTINGS, tagger_path=str(tagger_dir(tmp_path / "lilt")), tagger_mode="off")
    assert sha(unused) == sha()


def test_other_tesseract_data_or_versions_change_it(monkeypatch) -> None:
    before = sha()
    monkeypatch.setattr(
        fp, "tesseract_identity", lambda: {"tesseract": "tesseract 5.5.0", "tessdata/eng": "new"}
    )
    assert sha() != before
    monkeypatch.setattr(fp, "tesseract_identity", lambda: {"tesseract": "tesseract 5.6.0"})
    assert sha() != before


def test_another_rapidocr_version_or_ocr_setup_changes_it(monkeypatch) -> None:
    before = sha()
    assert sha(ocr="tesseract+rapid-w3") != before
    assert sha(ocr="tesseract") != before
    real = fp._version
    monkeypatch.setattr(fp, "_version", lambda p: "9.9.9" if p == "rapidocr" else real(p))
    assert sha() != before


def test_a_changed_learned_file_changes_it(monkeypatch, tmp_path) -> None:
    for folder in fp.LEARNED_DIRS:
        (tmp_path / folder).mkdir()
        for path in (fp.PACKAGE / folder).glob("*.json"):
            (tmp_path / folder / path.name).write_bytes(path.read_bytes())
    monkeypatch.setattr(fp, "PACKAGE", tmp_path)
    before = sha()
    model = tmp_path / "calibration" / "field_confidence.json"
    model.write_text(model.read_text() + " ")  # a refit confidence model
    assert sha() != before


@pytest.mark.parametrize(
    "change",
    [
        {"date_order": "MDY"},
        {"min_field_confidence": 0.95},
        {"llm_mode": "fill"},
        {"line_items_required": False},
        {"proposers": ("llm:check",)},
    ],
)
def test_settings_that_change_the_output_change_it(change) -> None:
    assert sha(replace(SETTINGS, **change)) != sha()


def test_settings_that_cannot_change_the_output_do_not(tmp_path) -> None:
    def config(**kw) -> AppConfig:
        base = {
            "database_url": "postgresql+psycopg://a@b/c",
            "blob_dir": tmp_path / "blobs",
            "max_upload_bytes": 1000,
            "extraction": SETTINGS,
        }
        return AppConfig(**(base | kw))

    reference = config().config_sha256
    assert config(database_url="postgresql+psycopg://x@y/z").config_sha256 == reference
    assert config(blob_dir=tmp_path / "other", max_upload_bytes=5).config_sha256 == reference
    assert config(api_key="k", retention_days=30, cookie_secure=False).config_sha256 == reference
    assert config(auth="accounts", public_origin="https://x").config_sha256 == reference


class Models(BaseHTTPRequestHandler):
    served: list = []

    def do_GET(self) -> None:  # noqa: N802 - the http.server interface
        body = json.dumps({"object": "list", "data": Models.served}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def llm_server(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), Models)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("DOCUMIND_LLM_URL", f"http://127.0.0.1:{server.server_port}")
    yield Models
    server.shutdown()


LLM = replace(SETTINGS, llm_mode="fill")


def test_the_model_behind_the_same_llm_url_counts(llm_server) -> None:
    llm_server.served = [{"id": "/models/qwen-2b.gguf", "meta": {"size": 1, "n_params": 2}}]
    first = sha(LLM)
    assert sha(LLM) == first  # asked again: the same model, the same fingerprint
    llm_server.served = [{"id": "/models/qwen-2b.gguf", "meta": {"size": 9, "n_params": 4}}]
    assert sha(LLM) != first  # another file at the same path: caught by its size
    llm_server.served = [{"id": "/models/qwen-4b.gguf", "meta": {"size": 1, "n_params": 2}}]
    assert sha(LLM) != first


def test_an_llm_that_does_not_answer_is_never_matched(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMIND_LLM_URL", "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.setattr(fp, "LLM_TIMEOUT", 0.5)
    record = fp.fingerprint(LLM, True, "tesseract+rapid-w2")
    assert record["llm"]["model"] == "unverified"
    assert sha(LLM) != sha(LLM)  # no two uploads can share an extraction meanwhile


def test_the_llm_does_not_count_when_it_is_off(llm_server) -> None:
    llm_server.served = [{"id": "a"}]
    before = sha()
    llm_server.served = [{"id": "b"}]
    assert sha() == before


def test_a_large_file_is_hashed_once_until_it_changes(tmp_path, monkeypatch) -> None:
    path = tmp_path / "model.onnx"
    path.write_bytes(b"x" * 3_000_000)
    reads = []
    real_open = Path.open

    def counting_open(self, *args, **kwargs):
        if self == path and "r" in (args[0] if args else kwargs.get("mode", "r")):
            reads.append(1)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counting_open)
    first = fp.file_sha256(path)
    assert fp.file_sha256(path) == first and len(reads) == 1
    path.write_bytes(b"y" * 3_000_001)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert fp.file_sha256(path) != first and len(reads) == 2


# --- ADR-0075: the code that reads documents ----------------------------------------------------


def package(root: Path, files: dict[str, bytes]) -> Path:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(content)
    return root


CODE = {"extraction/labels.py": b"A = 1\n", "api/app.py": b"B = 1\n", "cli.py": b"C = 1\n"}


def test_changed_reading_code_changes_it(monkeypatch) -> None:
    before = sha()
    monkeypatch.setattr(fp, "running_code", lambda: "another commit")
    assert sha() != before


def test_only_code_that_reads_documents_counts(tmp_path) -> None:
    before = fp.code_sha256(package(tmp_path / "a", CODE))
    page = CODE | {"api/app.py": b"B = 2\n", "cli.py": b"C = 2\n"}
    assert fp.code_sha256(package(tmp_path / "b", page)) == before
    rule = CODE | {"extraction/labels.py": b"A = 2\n"}
    assert fp.code_sha256(package(tmp_path / "c", rule)) != before
    new = CODE | {"brand_new/module.py": b""}  # unlisted: it counts
    assert fp.code_sha256(package(tmp_path / "d", new)) != before


def test_line_endings_do_not_count(tmp_path) -> None:
    windows = {name: content.replace(b"\n", b"\r\n") for name, content in CODE.items()}
    unix = fp.code_sha256(package(tmp_path / "a", CODE))
    assert fp.code_sha256(package(tmp_path / "b", windows)) == unix


def test_everything_listed_as_not_reading_exists() -> None:
    assert all((fp.PACKAGE / name).exists() for name in fp.NOT_READING)


def test_another_library_version_changes_it(monkeypatch) -> None:
    before = sha()
    real = fp._version
    monkeypatch.setattr(fp, "_version", lambda p: "9.9.9" if p == "pypdfium2" else real(p))
    assert sha() != before
