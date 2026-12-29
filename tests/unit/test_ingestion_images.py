import io
import struct
import zlib

import numpy as np
import pytest
from PIL import Image

from documind.ingestion.images import ImageRejected, decode_image


def _encode(image: Image.Image, fmt: str, **kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt, **kwargs)
    return buffer.getvalue()


def test_png_and_jpeg_decode_to_grayscale() -> None:
    image = Image.new("RGB", (40, 20), (200, 30, 30))
    for fmt in ("PNG", "JPEG"):
        gray = decode_image(_encode(image, fmt))
        assert gray.shape == (20, 40) and gray.dtype == np.uint8


def test_exif_rotation_from_the_camera_is_applied() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise to display
    data = _encode(Image.new("L", (40, 20), 255), "JPEG", exif=exif)
    assert decode_image(data).shape == (40, 20)  # width and height swapped


def test_a_disguised_or_unsupported_file_is_rejected() -> None:
    for data in (b"%PDF-1.7 not an image", b"GIF89a....", b"", b"\x00" * 64):
        with pytest.raises(ImageRejected) as e:
            decode_image(data)
        assert e.value.code == "unsupported_format"


def test_truncated_data_is_rejected_as_corrupt() -> None:
    data = _encode(Image.new("L", (300, 300), 128), "PNG")
    with pytest.raises(ImageRejected) as e:
        decode_image(data[: len(data) // 2])
    assert e.value.code == "corrupt_image"


def test_a_tiny_file_declaring_huge_dimensions_is_rejected_before_decoding() -> None:
    """A decompression bomb: a PNG header claiming 100,000 x 100,000 pixels (10 gigapixels)
    in a file of a few dozen bytes. It must be refused without allocating the pixels."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 100_000, 100_000, 8, 0, 0, 0, 0)
    bomb = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b"")
    assert len(bomb) < 100
    with pytest.raises(ImageRejected) as e:
        decode_image(bomb)
    assert e.value.code == "image_too_large"
