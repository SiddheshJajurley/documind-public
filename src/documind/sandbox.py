"""Parse untrusted files in a child process with time and memory limits.
Design: docs/SANDBOX_DESIGN.md (Stage 2.5, experiment E27).

Only the code that reads untrusted bytes runs here: PDFium (open, count pages, render, extract
words) and Pillow (decode a JPEG or PNG), both C libraries. OCR and extraction stay in the
worker and only see the numpy arrays this returns.

- `Sandbox`: one long-lived child (started with "spawn"), used one file at a time. Replaced
  after `max_files` files and after any failure.
  - **time:** the parent waits `timeout` seconds, then kills the child: `parse_timeout`;
  - **memory** (Linux): the child may grow `memory_mb` beyond its size at start
    (`RLIMIT_AS`); past that, allocations fail inside it: `too_complex`. Windows has no
    `RLIMIT_AS`: only the time limit and the size guard apply there;
  - **crash:** the pipe closes: `parser_crashed`, with the exit code.
- `InProcess`: the same interface without a child, for unit tests and quick scripts.

Every failure caused by the file is a `ParseRejected` with a code; the caller does not retry it.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np
import pypdfium2 as pdfium

from documind.ingestion.images import ImageRejected, decode_image
from documind.pdf.text_layer import PageTooLarge, RenderedPage, UnsupportedPageError, open_page

PARSE_TIMEOUT = 30.0  # seconds; a clean page takes 0.1-0.5 s
MEMORY_MB = 1536  # growth allowed in the child beyond its size at start (Linux)
MAX_FILES = 50  # files per child before it is replaced


class ParseRejected(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def parse_pdf(data: bytes, dpi: float, index: int = 0) -> RenderedPage:
    """One page of a PDF (the first by default): page count, render (size-guarded), words."""
    try:
        return open_page(data, index, dpi)
    except pdfium.PdfiumError as e:
        code = "encrypted_pdf" if "password" in str(e).lower() else "corrupt_pdf"
        raise ParseRejected(code, str(e)) from e
    except IndexError as e:  # document[0] of a document with no pages
        raise ParseRejected("corrupt_pdf", "the PDF has no pages") from e
    except UnsupportedPageError as e:
        raise ParseRejected("unsupported_page", str(e)) from e
    except PageTooLarge as e:
        raise ParseRejected("page_too_large", str(e)) from e


def parse_image(data: bytes) -> np.ndarray:
    try:
        return decode_image(data)
    except ImageRejected as e:
        raise ParseRejected(e.code, str(e)) from e


class InProcess:
    """No child process: the same calls, run here."""

    last_peak_mb: int | None = None

    def pdf(self, data: bytes, dpi: float, index: int = 0) -> RenderedPage:
        return parse_pdf(data, dpi, index)

    def image(self, data: bytes) -> np.ndarray:
        return parse_image(data)

    def close(self) -> None:
        pass


@dataclass
class _Child:
    process: mp.Process
    conn: object
    files: int = 0


class Sandbox:
    def __init__(
        self, timeout: float = PARSE_TIMEOUT, memory_mb: int = MEMORY_MB, max_files: int = MAX_FILES
    ) -> None:
        self.timeout, self.memory_mb, self.max_files = timeout, memory_mb, max_files
        self.last_peak_mb: int | None = None  # the child's peak memory so far (Linux), in MB
        self._child: _Child | None = None
        self._lock = threading.Lock()

    def pdf(self, data: bytes, dpi: float, index: int = 0) -> RenderedPage:
        return self._call("pdf", data, dpi, index)

    def image(self, data: bytes) -> np.ndarray:
        return self._call("image", data)

    def close(self) -> None:
        with self._lock:
            self._stop()

    def __enter__(self) -> Sandbox:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _call(self, op: str, *args):
        with self._lock:
            child = self._child or self._start()
            child.conn.send((op, args))
            if not child.conn.poll(self.timeout):
                self._stop(kill=True)
                raise ParseRejected("parse_timeout", f"parsing took over {self.timeout:g} s")
            try:
                status, payload, peak_mb = child.conn.recv()
            except (EOFError, ConnectionError, OSError):
                child.process.join(5)
                code = child.process.exitcode
                self._stop(kill=True)
                raise ParseRejected(
                    "parser_crashed", f"the parser exited with code {code}"
                ) from None
            self.last_peak_mb = peak_mb
            child.files += 1
            if status != "ok" or child.files >= self.max_files:
                self._stop()  # after any failure, the next file gets a fresh child
            if status == "ok":
                return payload
            if status == "rejected":
                raise ParseRejected(*payload)
            raise RuntimeError(f"parser error: {payload}")

    def _start(self) -> _Child:
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=_serve, args=(child, self.memory_mb), daemon=True)
        process.start()
        child.close()
        self._child = _Child(process, parent)
        return self._child

    def _stop(self, kill: bool = False) -> None:
        child, self._child = self._child, None
        if child is None:
            return
        if kill:
            child.process.kill()
        else:
            try:
                child.conn.send(None)
            except (OSError, ValueError):
                child.process.kill()
        child.process.join(5)
        if child.process.is_alive():
            child.process.kill()
            child.process.join()
        child.conn.close()


# --- the child ------------------------------------------------------------------------------


def _limit_memory(memory_mb: int) -> None:
    """Allow `memory_mb` of growth beyond the child's size now (it has already imported numpy,
    PDFium and Pillow, and for `python -m` the whole package)."""
    if sys.platform == "win32" or not memory_mb:
        return
    import resource

    with open("/proc/self/status") as f:
        size_kb = next(int(line.split()[1]) for line in f if line.startswith("VmSize:"))
    limit = size_kb * 1024 + memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _peak_mb() -> int | None:
    if sys.platform == "win32":
        return None
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def _test_sleep(seconds: float) -> None:
    time.sleep(seconds)


def _test_exit(code: int) -> None:
    os._exit(code)


def _test_allocate(megabytes: int) -> int:
    return len(bytearray(megabytes * 1024 * 1024))


OPS = {
    "pdf": parse_pdf,
    "image": parse_image,
    # Test hooks (tests/integration/test_sandbox.py, E27): a hang, a crash, an over-allocation.
    "_test_sleep": _test_sleep,
    "_test_exit": _test_exit,
    "_test_allocate": _test_allocate,
}


def _serve(conn, memory_mb: int) -> None:
    _limit_memory(memory_mb)
    while True:
        try:
            request = conn.recv()
        except (EOFError, OSError):
            return
        if request is None:
            return
        op, args = request
        try:
            reply = ("ok", OPS[op](*args))
        except ParseRejected as e:
            reply = ("rejected", (e.code, e.detail))
        except MemoryError:
            reply = ("rejected", ("too_complex", "over the parser's memory limit"))
        except Exception as e:  # noqa: BLE001 - reported to the parent, which raises it
            reply = ("error", f"{type(e).__name__}: {e}")
        conn.send((*reply, _peak_mb()))
