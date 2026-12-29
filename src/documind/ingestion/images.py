"""Decode an uploaded photo or scan into a grayscale array, safely.

Edge cases handled here, in this order:

1. **Unsupported or disguised format.** The file's first bytes (its signature) must say JPEG
   or PNG. The filename and the declared content type are never trusted (OWASP, INF-23).
2. **Huge image / decompression bomb.** A small file can declare enormous dimensions.
   `Image.open` reads only the header, so the pixel count is checked *before* any pixel is
   decoded and before memory is allocated for them.
3. **Corrupt data.** A file with a valid signature but broken content fails while decoding;
   that becomes a clear rejection, never a crash and never a half-decoded image.
4. **Phone orientation.** Cameras often store the pixels sideways and record the rotation in
   EXIF metadata. `exif_transpose` applies it, so "upside down in the file" is not mistaken
   for "upside down on the table".
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

SIGNATURES = {
    "jpeg": b"\xff\xd8\xff",
    "png": b"\x89PNG\r\n\x1a\n",
}
MAX_PIXELS = 40_000_000  # proposal E.9; a 12-megapixel phone photo is well under it


class ImageRejected(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code  # unsupported_format | image_too_large | corrupt_image


def sniff_format(data: bytes) -> str | None:
    return next((name for name, sig in SIGNATURES.items() if data.startswith(sig)), None)


def decode_image(data: bytes, max_pixels: int = MAX_PIXELS) -> np.ndarray:
    if sniff_format(data) is None:
        raise ImageRejected("unsupported_format", "signature is not JPEG or PNG")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > max_pixels:
                raise ImageRejected(
                    "image_too_large", f"{image.width} x {image.height} exceeds {max_pixels} pixels"
                )
            image.load()  # decode now, so truncated or broken data fails here
            upright = ImageOps.exif_transpose(image)
            return np.asarray(upright.convert("L"), dtype=np.uint8)
    except ImageRejected:
        raise
    except Image.DecompressionBombError as e:
        # Pillow's own guard fires inside Image.open for absurd headers (over ~179 MP).
        raise ImageRejected("image_too_large", str(e)) from e
    except (
        OSError,
        SyntaxError,
        ValueError,
        UnidentifiedImageError,
    ) as e:
        raise ImageRejected("corrupt_image", str(e)) from e
