"""Tesseract adapter, run natively or inside the documind/tesseract Docker image.

Tesseract accepts a text file listing several images and returns one TSV with a page number
per image. Batching like this pays the process (or container) start-up cost once per batch
instead of once per image, which matters when every page is read in several views.

Docker modes (measured on the development laptop, 2026-10-21):
- default: a new container per call, `docker run --rm`, 0.70-0.88 s of overhead per call;
- `persistent=True`: one container kept running and `docker exec` per call, 0.29-0.35 s.
  Calls from several threads are safe: each uses its own subfolder of the shared mount.
`threads` sets OMP_THREAD_LIMIT, so several Tesseract calls running in parallel share the
CPU cores instead of each trying to use all of them.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from documind.domain.geometry import BBox
from documind.ocr.base import OcrEngineError, OcrWord

DEFAULT_DOCKER_IMAGE = "documind/tesseract:5.5"


class TesseractEngine:
    name = "tesseract"

    def __init__(
        self,
        *,
        docker_image: str | None = None,
        executable: str = "tesseract",
        lang: str = "eng",
        timeout_s: float = 900.0,
        persistent: bool = False,
        threads: int | None = None,
    ) -> None:
        self.docker_image = docker_image
        self.executable = executable
        self.lang = lang
        self.timeout_s = timeout_s
        self.persistent = persistent and docker_image is not None
        self.threads = threads
        self._container: str | None = None
        self._shared: Path | None = None
        self._lock = threading.Lock()

    @classmethod
    def autodetect(
        cls, persistent: bool = False, threads: int | None = None
    ) -> TesseractEngine | None:
        """A native install if one is on PATH, else the Docker image if it exists, else None."""
        if shutil.which("tesseract"):
            return cls(threads=threads)
        if shutil.which("docker"):
            probe = subprocess.run(
                ["docker", "image", "inspect", DEFAULT_DOCKER_IMAGE],
                capture_output=True,
                check=False,
            )
            if probe.returncode == 0:
                return cls(
                    docker_image=DEFAULT_DOCKER_IMAGE, persistent=persistent, threads=threads
                )
        return None

    def close(self) -> None:
        """Stop the persistent container (if any) and delete its shared folder."""
        with self._lock:
            if self._container:
                subprocess.run(
                    ["docker", "rm", "-f", self._container], capture_output=True, check=False
                )
                self._container = None
            if self._shared:
                shutil.rmtree(self._shared, ignore_errors=True)
                self._shared = None

    def __enter__(self) -> TesseractEngine:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _ensure_container(self) -> str:
        with self._lock:
            if self._container is None:
                self._shared = Path(tempfile.mkdtemp(prefix="documind-ocr-shared-"))
                name = f"documind-tesseract-{os.getpid()}-{uuid.uuid4().hex[:6]}"
                started = subprocess.run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--rm",
                        "--name",
                        name,
                        "-v",
                        f"{self._shared}:/data",
                        "--entrypoint",
                        "sleep",
                        self.docker_image,
                        "infinity",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if started.returncode != 0:
                    raise OcrEngineError(f"cannot start the Tesseract container: {started.stderr}")
                self._container = name
                atexit.register(self.close)
            return self._container

    def _workdir(self) -> tempfile.TemporaryDirectory:
        if self.persistent:
            self._ensure_container()
            return tempfile.TemporaryDirectory(prefix="job-", dir=self._shared)
        return tempfile.TemporaryDirectory(prefix="documind-ocr-")

    def version(self) -> str:
        result = self._run(["--version"], workdir=None)
        return (result.stdout or result.stderr).splitlines()[0].strip()

    def recognize_batch(
        self,
        images: Sequence[np.ndarray],
        psm: int,
        dpi: Sequence[int],
        charset: str | None = None,
    ) -> list[list[OcrWord]]:
        if len(images) != len(dpi):
            raise ValueError("one dpi value is needed per image")
        if not images:
            return []
        with self._workdir() as tmp:
            workdir = Path(tmp)
            names = []
            for i, (image, image_dpi) in enumerate(zip(images, dpi, strict=True)):
                name = f"{i:04d}.png"
                # Tesseract reads the resolution from the PNG; without it, it guesses 70 DPI.
                # compress_level=1: the file lives for one call, so fast beats small
                # (default compression cost about 0.2 s per image in the E16 profile).
                Image.fromarray(image).save(
                    workdir / name, dpi=(image_dpi, image_dpi), compress_level=1
                )
                names.append(name)
            listing = "\n".join(self._path_for_engine(workdir, n) for n in names) + "\n"
            (workdir / "images.txt").write_text(listing, encoding="utf-8")
            self._run(
                [
                    self._path_for_engine(workdir, "images.txt"),
                    self._path_for_engine(workdir, "out"),
                    "-l",
                    self.lang,
                    "--psm",
                    str(psm),
                    *(["-c", f"tessedit_char_whitelist={charset}"] if charset else []),
                    "tsv",
                ],
                workdir=workdir,
            )
            pages = parse_tsv((workdir / "out.tsv").read_text(encoding="utf-8"))
        return [pages.get(i + 1, []) for i in range(len(images))]

    def detect_orientation(self, image: np.ndarray, dpi: int) -> Orientation | None:
        """Tesseract's orientation and script detection (page segmentation mode 0).

        Returns None when Tesseract cannot decide, which happens on pages with too few or too
        blurry characters. Callers must treat None as "unknown", not as "upright".
        """
        with self._workdir() as tmp:
            workdir = Path(tmp)
            Image.fromarray(image).save(workdir / "page.png", dpi=(dpi, dpi), compress_level=1)
            try:
                result = self._run(
                    [self._path_for_engine(workdir, "page.png"), "-", "--psm", "0"],
                    workdir=workdir,
                )
            except OcrEngineError:
                return None
        return parse_osd(result.stdout)

    def _path_for_engine(self, workdir: Path, name: str) -> str:
        if not self.docker_image:
            return str(workdir / name)
        return f"/data/{workdir.name}/{name}" if self.persistent else f"/data/{name}"

    def _run(self, args: list[str], workdir: Path | None) -> subprocess.CompletedProcess[str]:
        limit = ["-e", f"OMP_THREAD_LIMIT={self.threads}"] if self.threads else []
        env = None
        if self.docker_image and self.persistent:
            command = ["docker", "exec", *limit, self._ensure_container(), "tesseract", *args]
        elif self.docker_image:
            mount = ["-v", f"{workdir}:/data"] if workdir else []
            command = ["docker", "run", "--rm", *limit, *mount, self.docker_image, *args]
        else:
            command = [self.executable, *args]
            if self.threads:
                env = {**os.environ, "OMP_THREAD_LIMIT": str(self.threads)}
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
                env=env,
            )
        except FileNotFoundError as e:
            raise OcrEngineError(f"cannot start {command[0]!r}: {e}") from e
        except subprocess.TimeoutExpired as e:
            raise OcrEngineError(f"Tesseract timed out after {self.timeout_s} s") from e
        if result.returncode != 0:
            raise OcrEngineError(
                f"Tesseract exited with {result.returncode}: {result.stderr[-500:]}"
            )
        return result


@dataclass(frozen=True, slots=True)
class Orientation:
    rotate_clockwise: int  # 0, 90, 180 or 270: how far to turn the image to make text upright
    confidence: float  # Tesseract's orientation confidence; not a probability


def parse_osd(text: str) -> Orientation | None:
    """Parse lines such as 'Rotate: 270' and 'Orientation confidence: 9.84'."""
    values = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        values[key.strip()] = value.strip()
    try:
        return Orientation(int(values["Rotate"]), float(values["Orientation confidence"]))
    except (KeyError, ValueError):
        return None


def parse_tsv(tsv: str) -> dict[int, list[OcrWord]]:
    """Parse Tesseract's TSV output into words per page number (1-based).

    Only level-5 rows are words. Rows with confidence -1 are layout containers, not text.
    """
    lines = tsv.splitlines()
    if not lines or not lines[0].startswith("level"):
        raise OcrEngineError("unexpected Tesseract TSV header")
    pages: dict[int, list[OcrWord]] = {}
    for line in lines[1:]:
        fields = line.split("\t", 11)
        if len(fields) < 12 or fields[0] != "5":
            continue
        text = fields[11].strip()
        conf = float(fields[10])
        if not text or conf < 0:
            continue
        page, block, paragraph, line_no = (int(f) for f in fields[1:5])
        left, top, width, height = (int(f) for f in fields[6:10])
        pages.setdefault(page, []).append(
            OcrWord(
                text=text,
                confidence=conf / 100.0,
                box=BBox(left, top, left + width, top + height),
                line_id=block * 1_000_000 + paragraph * 1_000 + line_no,
            )
        )
    return pages
