"""Content-addressed blob store on the local filesystem (ADR-0011).

A blob is stored at <root>/<aa>/<bb>/<sha256>, named by the hash of its bytes:
- the same bytes always land at the same place, so duplicates cost nothing;
- the uploader's filename is never part of the path (OWASP file-upload advice);
- writes are atomic (a temporary file in the same directory, then os.replace), so a reader never
  sees half a file, even if the writer dies.

The interface is kept narrow so an S3 implementation can replace it without changing callers.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

SHA256 = re.compile(r"[0-9a-f]{64}")


class BlobStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def path(self, sha256: str) -> Path:
        if not SHA256.fullmatch(sha256):
            raise ValueError("not a sha256 hex digest")
        return self.root / sha256[:2] / sha256[2:4] / sha256

    def put_bytes(self, data: bytes) -> str:
        sha256 = hashlib.sha256(data).hexdigest()
        target = self.path(sha256)
        if target.exists():
            return sha256
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".incoming-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, target)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
        return sha256

    def read(self, sha256: str) -> bytes:
        return self.path(sha256).read_bytes()

    def exists(self, sha256: str) -> bool:
        return self.path(sha256).is_file()

    def delete(self, sha256: str) -> None:
        self.path(sha256).unlink(missing_ok=True)

    def iter_hashes(self):
        """Every stored blob's hash (for fsck, Stage 4.3)."""
        if not self.root.is_dir():
            return
        for path in self.root.glob("*/*/*"):
            if path.is_file() and SHA256.fullmatch(path.name):
                yield path.name

    def temp_files(self):
        """Leftovers of writes that died before their rename (`.incoming-*`)."""
        if self.root.is_dir():
            yield from self.root.glob("*/*/.incoming-*")
