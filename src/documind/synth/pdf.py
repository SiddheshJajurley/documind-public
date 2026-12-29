"""A minimal hand-written PDF: one page of text in one standard font.

Written by hand (no PDF library) so test documents depend only on the standard library, and
so the exact text, font and position of every word is known.

The hostile-PDF corpus (E26, docs/TEXT_LAYER_TRUST_DESIGN.md) also needs what real PDFs can do to
make the text layer differ from the page a person sees: a page image under the text (a scan with
an OCR layer), invisible or white text, images drawn over text, and a ToUnicode map that makes the
extracted characters differ from the drawn glyphs. Without those options the output is
byte-identical to before.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


@dataclass(frozen=True, slots=True)
class TextRun:
    x: float  # points from the left edge
    y: float  # baseline, points from the TOP edge (converted when writing the PDF)
    size: float
    text: str
    mode: int = 0  # text render mode: 0 drawn, 3 invisible (an OCR layer over a scan)
    gray: float = 0.0  # fill colour: 0 black, 1 white


@dataclass(frozen=True)
class Overlay:
    """A grayscale image drawn over the text: top-left (x, y) and size (w, h) in points."""

    x: float
    y: float
    w: float
    h: float
    image: np.ndarray


@dataclass(frozen=True, slots=True)
class TrueItem:
    """A line item as the generator wrote it: the ground truth for scoring."""

    description: str
    quantity: int
    unit_price: Decimal
    amount: Decimal


def money(value: Decimal) -> str:
    """1476 -> '1,476.00' (US/UK style: comma for thousands, point for decimals)."""
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def write_pdf(
    runs: list[TextRun],
    font: str,
    width_pt: float,
    height_pt: float,
    *,
    image: np.ndarray | None = None,
    overlays: Sequence[Overlay] = (),
    to_unicode: dict[str, str] | None = None,
) -> bytes:
    """`image`: a grayscale page image drawn under the text, full page. `overlays`: images drawn
    over the text. `to_unicode`: characters whose *extracted* text differs from the drawn glyph,
    e.g. {"7": "1"}."""
    pictures = ([image] if image is not None else []) + [o.image for o in overlays]
    first = 6 + (to_unicode is not None)  # object number of the first image
    ops = []
    if image is not None:
        ops.append(f"q {width_pt:g} 0 0 {height_pt:g} 0 0 cm /Im{first} Do Q")
    ops.append("BT")
    mode, gray = 0, 0.0
    for run in runs:
        if run.mode != mode:
            mode = run.mode
            ops.append(f"{mode} Tr")
        if run.gray != gray:
            gray = run.gray
            ops.append(f"{gray:g} g")
        escaped = run.text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"/F1 {run.size:g} Tf 1 0 0 1 {run.x:g} {height_pt - run.y:g} Tm ({escaped}) Tj")
    ops.append("ET")
    for k, o in enumerate(overlays, start=first + (image is not None)):
        ops.append(f"q {o.w:g} 0 0 {o.h:g} {o.x:g} {height_pt - o.y - o.h:g} cm /Im{k} Do Q")
    stream = "\n".join(ops).encode("latin-1")
    resources = "/Font << /F1 5 0 R >>"
    if pictures:
        names = " ".join(f"/Im{first + k} {first + k} 0 R" for k in range(len(pictures)))
        resources += f" /XObject << {names} >>"
    unicode = " /ToUnicode 6 0 R" if to_unicode is not None else ""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:g} {height_pt:g}] "
            f"/Resources << {resources} >> /Contents 4 0 R >>"
        ).encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        (
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding"
            f"{unicode} >>"
        ).encode(),
    ]
    if to_unicode is not None:
        objects.append(_stream(_cmap(to_unicode)))
    objects += [_image(picture) for picture in pictures]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _stream(data: bytes, extra: str = "") -> bytes:
    return f"<< {extra}/Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"


def _image(gray: np.ndarray) -> bytes:
    h, w = gray.shape
    return _stream(
        zlib.compress(gray.astype("uint8").tobytes()),
        f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray "
        "/BitsPerComponent 8 /Filter /FlateDecode ",
    )


def _cmap(remap: dict[str, str]) -> bytes:
    """A ToUnicode CMap for codes 32-126: each maps to itself unless `remap` says otherwise."""
    pairs = [
        f"<{code:02X}> <{ord(remap.get(chr(code), chr(code))):04X}>" for code in range(32, 127)
    ]
    body = [
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def",
        "1 begincodespacerange <00> <FF> endcodespacerange",
    ]
    for start in range(0, len(pairs), 100):
        chunk = pairs[start : start + 100]
        body += [f"{len(chunk)} beginbfchar", *chunk, "endbfchar"]
    body.append("endcmap CMapName currentdict /CMap defineresource pop end end")
    return "\n".join(body).encode()
