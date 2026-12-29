"""ADR-0077: importing a folder."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from documind import importer


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "2026").mkdir()
    (tmp_path / "a.pdf").write_bytes(b"%PDF a")
    (tmp_path / "2026" / "b.JPG").write_bytes(b"\xff\xd8\xff b")
    (tmp_path / "notes.txt").write_text("not an invoice")
    return tmp_path


def test_only_documents_are_found_and_subfolders_count(folder) -> None:
    assert [p.name for p in importer.files_in(folder)] == ["a.pdf", "b.JPG"]


def test_new_known_and_refused_files_are_told_apart(folder) -> None:
    (folder / "c.png").write_bytes(b"not a png")
    answers = {"a.pdf": (202, {"deduplicated": False}), "b.JPG": (202, {"deduplicated": True}),
               "c.png": (415, {"code": "unsupported_media_type", "title": "Only PDF"})}  # fmt: skip
    report = importer.import_folder(folder, lambda name, _d: answers[name], lambda _s: None)
    assert (report["files"], report["new"], report["already_there"]) == (3, 1, 1)
    assert report["refused"] == [{"file": "c.png", "reason": "unsupported_media_type"}]


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_stops_at_once(folder, status) -> None:
    calls = []
    with pytest.raises(importer.ImportFailed, match="key"):
        importer.import_folder(folder, lambda n, _d: (calls.append(n), (status, {}))[1], print)
    assert len(calls) == 1


def test_no_connection_stops_with_the_file_it_reached(folder) -> None:
    def down(_name, _data):
        raise ConnectionRefusedError

    with pytest.raises(importer.ImportFailed, match="a.pdf"):
        importer.import_folder(folder, down, print)


def test_the_key_never_goes_out_unencrypted() -> None:
    with pytest.raises(importer.ImportFailed, match="https"):
        importer.uploader("http://example.com", "key")


def test_the_upload_is_what_the_api_expects() -> None:
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen["key"], seen["path"] = self.headers["X-API-Key"], self.path
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(json.dumps({"deduplicated": False}).encode())

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    upload = importer.uploader(f"http://127.0.0.1:{server.server_port}", "secret")
    assert upload('in"voice\r\n.pdf', b"%PDF\x00\xff") == (202, {"deduplicated": False})
    server.server_close()
    assert seen["key"] == "secret" and seen["path"] == "/v1/documents"
    assert b'name="file"; filename="in_voice__.pdf"' in seen["body"]
    assert b"\r\n\r\n%PDF\x00\xff\r\n--" in seen["body"]


def test_the_key_is_read_from_the_settings_file(tmp_path) -> None:
    path = tmp_path / "prod.env"
    assert importer.key_from(path) is None
    path.write_text("POSTGRES_PASSWORD=a\nDOCUMIND_API_KEY=b\n")
    assert importer.key_from(path) == "b"
