"""`python -m documind import FOLDER`: upload every invoice in a folder to a running DocuMind
(ADR-0077). It uses the same upload as the page and a program's API key, which may upload and
read only, so nothing here can approve or change a document. A file already there is recognised
by its content, so an interrupted import is simply run again."""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import ssl
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

SUFFIXES = (".pdf", ".jpg", ".jpeg", ".png")
LOCAL = "documind.localhost"


class ImportFailed(RuntimeError):
    pass


def files_in(folder: Path) -> list[Path]:
    """Every PDF, JPEG and PNG in the folder and below it; links are not followed out of it."""
    found = []
    for here, folders, names in os.walk(folder, followlinks=False):
        folders.sort()
        for name in sorted(names):
            path = Path(here, name)
            if path.suffix.lower() in SUFFIXES and path.is_file() and not path.is_symlink():
                found.append(path)
    return found


class _LocalHTTPS(http.client.HTTPSConnection):
    """documind.localhost is this computer, which browsers know and Windows' resolver does not.
    The certificate is still checked against the name."""

    def connect(self) -> None:
        raw = socket.create_connection(("127.0.0.1", self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def uploader(url: str, key: str | None, ca: Path | None = None) -> Callable:
    """(name, bytes) -> (status, answer), one connection per file."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImportFailed(f"not an address: {url}")
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ImportFailed(
            "documents and the key are only sent over https:// (or to this computer)"
        )

    def connect() -> http.client.HTTPConnection:
        if parts.scheme == "http":
            return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=60)
        context = ssl.create_default_context()
        if ca is not None:
            context.load_verify_locations(ca)
        kind = _LocalHTTPS if parts.hostname == LOCAL else http.client.HTTPSConnection
        return kind(parts.hostname, parts.port or 443, timeout=60, context=context)

    def upload(name: str, data: bytes) -> tuple[int, dict]:
        boundary = uuid.uuid4().hex
        safe = re.sub(r'[\r\n"\\]', "_", name)
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        )
        body = head.encode() + data + f"\r\n--{boundary}--\r\n".encode()
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        if key:
            headers["X-API-Key"] = key
        connection = connect()
        try:
            connection.request("POST", "/v1/documents", body, headers)
            response = connection.getresponse()
            text = response.read()
        finally:
            connection.close()
        try:
            return response.status, json.loads(text)
        except ValueError:
            return response.status, {}

    return upload


def import_folder(folder: Path, upload: Callable, say=print) -> dict:
    """Stops at the first answer that would be the same for every file (no connection, wrong
    key); a file DocuMind refuses is reported and the rest go on."""
    files = files_in(folder)
    report = {"files": len(files), "new": 0, "already_there": 0, "refused": []}
    for n, path in enumerate(files, 1):
        name = path.relative_to(folder).as_posix()
        try:
            data = path.read_bytes()
        except OSError as e:
            report["refused"].append({"file": name, "reason": type(e).__name__})
            continue
        try:
            status, answer = upload(path.name, data)
        except ssl.SSLCertVerificationError as e:
            raise ImportFailed(
                "the certificate is not trusted: copy it to var/caddy-root.crt first "
                "(docs/runbooks/production.md, First start)"
            ) from e
        except OSError as e:
            raise ImportFailed(f"stopped at {name}: no connection ({type(e).__name__})") from e
        if status in (401, 403):
            raise ImportFailed("the API key was refused")
        if status == 202:
            kind = "already_there" if answer.get("deduplicated") else "new"
            report[kind] += 1
        else:
            kind = f"refused ({answer.get('title') or status})"
            report["refused"].append({"file": name, "reason": answer.get("code") or str(status)})
        say(f"{n}/{len(files)} {name}: {kind.replace('_', ' ')}")
    return report


def key_from(env_file: Path) -> str | None:
    """The program key of this computer's installation (var/prod.env)."""
    if not env_file.is_file():
        return None
    found = re.search(r"^DOCUMIND_API_KEY=(\S+)", env_file.read_text(encoding="utf-8"), re.M)
    return found[1] if found else None
