"""Hostile and broken input files, each with the outcomes it is allowed to have (experiment E27,
docs/SANDBOX_DESIGN.md). An outcome is "ok" (processed) or a rejection code.

Unlike `synth.hostile` (valid PDFs whose text layer lies), these attack the *parsers*: sizes that
explode in memory, structures that loop, bytes that lie about their format, truncation.
"""

from __future__ import annotations

import io
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image

from documind.synth.invoice import make_invoice

TEXT = b"BT /F1 12 Tf 50 50 Td (Invoice No: INV-1 Total 10.00 Date 01/02/2026) Tj ET"


@dataclass(frozen=True)
class HostileFile:
    name: str
    group: str
    make: Callable[[], bytes]
    allowed: frozenset[str]  # outcomes that are correct: "ok" or rejection codes


def raw_pdf(
    content: bytes,
    width: float = 595,
    height: float = 842,
    extra: tuple[bytes, ...] = (),
    xobjects: str = "",
    trailer: str = "",
) -> bytes:
    """A one-page PDF built byte by byte, so any part can be made wrong."""
    resources = "/Font << /F1 5 0 R >>" + (f" /XObject << {xobjects} >>" if xobjects else "")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:g} {height:g}] "
            f"/Resources << {resources} >> /Contents 4 0 R >>"
        ).encode(),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        *extra,
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        out += f"{o:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R {trailer}>>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _image_bomb_pdf(side: int) -> bytes:
    data = zlib.compress(bytes(side * side), 9)
    image = (
        (
            f"<< /Type /XObject /Subtype /Image /Width {side} /Height {side} "
            "/ColorSpace /DeviceGray "
            f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n"
        ).encode()
        + data
        + b"\nendstream"
    )
    return raw_pdf(
        TEXT + b"\nq 595 0 0 842 0 0 cm /Im6 Do Q", extra=(image,), xobjects="/Im6 6 0 R"
    )


def _recursive_form() -> bytes:
    form = (
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] "
        b"/Resources << /XObject << /Fm6 6 0 R >> >> /Length 11 >>\nstream\nq /Fm6 Do Q\nendstream"
    )
    return raw_pdf(TEXT + b"\nq /Fm6 Do Q", extra=(form,), xobjects="/Fm6 6 0 R")


def _page_tree_loop() -> bytes:
    return raw_pdf(TEXT).replace(b"/Kids [3 0 R]", b"/Kids [2 0 R]")


def _deep_nesting(depth: int) -> bytes:
    return raw_pdf(TEXT, extra=(b"<< /Deep " + b"[" * depth + b"]" * depth + b" >>",))


def _xref_past_end() -> bytes:
    data = raw_pdf(TEXT)
    at = data.rindex(b"startxref\n") + len(b"startxref\n")
    return data[:at] + b"999999999\n%%EOF\n"


def _zero_pages() -> bytes:
    return raw_pdf(TEXT).replace(b"/Kids [3 0 R] /Count 1", b"/Kids [] /Count 0")


def _encrypted() -> bytes:
    """A standard-security /Encrypt dictionary whose keys match no password, not even ""."""
    encrypt = (
        b"<< /Filter /Standard /V 1 /R 2 /O <" + b"41" * 32 + b"> /U <" + b"42" * 32 + b"> /P -4 >>"
    )
    return raw_pdf(
        TEXT,
        extra=(encrypt,),
        trailer="/Encrypt 6 0 R /ID [<0102030405060708> <0102030405060708>] ",
    )


def _many_operations(n: int) -> bytes:
    ops = b"\n".join(b"%d %d 1 1 re f" % (i % 590, (i // 590) % 840) for i in range(n))
    return raw_pdf(TEXT + b"\n" + ops)


def _png(width: int, height: int) -> bytes:
    """A PNG declaring width x height, with all-white rows (it compresses to almost nothing)."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    row = b"\x00" + b"\xff" * width
    compressor = zlib.compressobj(9)
    data = b"".join(compressor.compress(row) for _ in range(height)) + compressor.flush()
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", data) + chunk(b"IEND", b"")
    )


def _jpeg(width: int, height: int) -> bytes:
    """A small JPEG whose header is patched to declare width x height."""
    buffer = io.BytesIO()
    Image.new("L", (8, 8), 255).save(buffer, "JPEG")
    data = bytearray(buffer.getvalue())
    at = data.index(b"\xff\xc0")  # start of frame: length(2) precision(1) height(2) width(2)
    data[at + 5 : at + 9] = struct.pack(">HH", height, width)
    return bytes(data)


def _real_jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (400, 300), 200).save(buffer, "JPEG")
    return buffer.getvalue()


def _real_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (400, 300), 200).save(buffer, "PNG")
    return buffer.getvalue()


def _half(data: bytes) -> bytes:
    return data[: len(data) // 2]


OK = frozenset({"ok"})


def _f(*codes: str) -> frozenset[str]:
    return frozenset(codes)


HOSTILE_FILES: tuple[HostileFile, ...] = (
    # Size: the page declares an enormous area.
    HostileFile("page_6000pt", "size", lambda: raw_pdf(TEXT, 6000, 6000), OK),
    HostileFile("page_14400pt", "size", lambda: raw_pdf(TEXT, 14400, 14400), _f("page_too_large")),
    HostileFile("blank_page_3000pt_scan", "size", lambda: raw_pdf(b"", 3000, 3000), OK),
    HostileFile("sliver_1x50000pt", "size", lambda: raw_pdf(TEXT, 1, 50000), _f("page_too_large")),
    # Decompression: small files that expand.
    HostileFile("pdf_image_bomb_30000px", "decompression", lambda: _image_bomb_pdf(30000), OK),
    HostileFile("png_100mp", "decompression", lambda: _png(10000, 10000), _f("image_too_large")),
    HostileFile(
        "jpeg_declares_60000px", "decompression", lambda: _jpeg(60000, 60000), _f("image_too_large")
    ),
    # Structure: loops, recursion, nesting, broken cross-references.
    HostileFile("page_tree_loop", "structure", _page_tree_loop, _f("corrupt_pdf")),
    HostileFile("recursive_form", "structure", _recursive_form, OK),
    HostileFile("nesting_100k", "structure", lambda: _deep_nesting(100_000), OK),
    HostileFile("xref_past_end", "structure", _xref_past_end, _f("ok", "corrupt_pdf")),
    HostileFile("zero_pages", "structure", _zero_pages, _f("corrupt_pdf")),
    HostileFile("encrypted", "structure", _encrypted, _f("encrypted_pdf")),
    # Lies: the bytes are not what they claim.
    HostileFile(
        "pdf_header_jpeg_body", "lies", lambda: b"%PDF-1.7\n" + _real_jpeg(), _f("corrupt_pdf")
    ),
    HostileFile(
        "png_signature_pdf_body",
        "lies",
        lambda: b"\x89PNG\r\n\x1a\n" + make_invoice(1).pdf,
        _f("corrupt_image"),
    ),
    HostileFile(
        "truncated_pdf", "lies", lambda: _half(make_invoice(1).pdf), _f("ok", "corrupt_pdf")
    ),
    HostileFile("truncated_jpeg", "lies", lambda: _half(_real_jpeg()), _f("corrupt_image")),
    HostileFile("truncated_png", "lies", lambda: _half(_real_png()), _f("corrupt_image")),
    HostileFile(
        "not_a_document", "lies", lambda: b"MZ\x90\x00" + bytes(100), _f("unsupported_format")
    ),
    # Cost: a lot of drawing work in a legal-size file (16 MB, under the 20 MB upload limit).
    HostileFile("one_million_operations", "cost", lambda: _many_operations(1_000_000), OK),
)
