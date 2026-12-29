"""The identity of a benchmark manifest: one hash on every platform (sprint 1, S2; ADR-0071).

A manifest is a text file (JSON lines). The same content was stored with LF line endings by git
and with CRLF in a Windows checkout (`core.autocrlf=true`; Python's text mode also writes CRLF on
Windows). Hashing the raw bytes therefore gave two identities for one manifest: the frozen test
splits passed their integrity check only on Windows, and CI on Linux failed it. The canonical
form is the content with CRLF line endings turned into LF, which is exactly what git stores.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def canonical_bytes(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def canonical_sha256(path: Path) -> str:
    """sha256 of a text manifest's content with LF line endings, whatever the checkout."""
    return hashlib.sha256(canonical_bytes(Path(path).read_bytes())).hexdigest()
