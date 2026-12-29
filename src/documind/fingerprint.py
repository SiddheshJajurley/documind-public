"""What identifies an extraction's output: the extraction fingerprint (ADR-0069).

An upload of the same file with the same fingerprint reuses the stored extraction (one row per
document and `config_sha256`). So the fingerprint must change whenever the output can, and only
then. Before ADR-0069 it hashed the settings and the OCR setup's *name*: replacing a tagger's
weights in the same directory, the model an LLM URL serves, Tesseract's language data or a
learned file (the confidence model, the lexicons) left it unchanged, and an old extraction from
a different model was returned.

The record (`fingerprint`), every part deterministic:
- **settings**: the extraction settings, without paths and URLs (their contents count instead,
  so moving a model folder does not throw the cache away);
- **pipeline**: DocuMind's version, the text-layer check's version, the hash of every learned
  file shipped in the package (`lexicon/*.json`, `calibration/*.json`), the hash of the code that
  reads documents (ADR-0075: a fixed rule reads a file again) and the versions of the libraries
  that render and decode pages;
- **ocr**: the setup (engines and vote weight), Tesseract's version and the hash of its language
  data (or, run from Docker, the image's id), RapidOCR's and ONNX Runtime's versions (RapidOCR's
  models ship inside its wheel, so its version names them);
- **tagger** (when one is used): the hash of each file that defines it (weights, tokenizer,
  config, label map);
- **llm** (when used): the model the server says it serves (`/v1/models`: id and size), the
  prompt's hash, and the inference settings. Asked on every call, since the model behind a URL
  can be swapped at any time. If the server does not answer, the record gets a one-off value:
  that upload can never be matched with another (no reuse, rather than a wrong one).

Costs: a file is hashed once and again only when its size or modification time changes; the
OCR versions once per process (an engine is not upgraded under a running process).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict
from functools import cache
from importlib import metadata
from pathlib import Path

logger = logging.getLogger(__name__)
# 1: settings and the OCR setup's name only (before ADR-0069). 2: without the code (ADR-0075).
FINGERPRINT_VERSION = 3
PACKAGE = Path(__file__).resolve().parent
LEARNED_DIRS = ("lexicon", "calibration")
# Code that cannot change what a document reads as. Everything else counts, so a new module is
# part of the identity until someone lists it here (a needless re-read, never a stale result).
NOT_READING = (
    "api", "web", "storage", "jobs", "evaluation", "synth", "__main__.py", "accounts.py",
    "cli.py", "config.py", "fingerprint.py", "importer.py", "launch.py", "learning.py", "logs.py",
    "reporting.py",
)  # fmt: skip
LIBRARIES = ("pypdfium2", "opencv-python-headless", "numpy", "pillow")
TAGGER_FILES = (
    "model.onnx",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "config.json",
    "documind_tagger.json",
)
LLM_TIMEOUT = 2.0  # seconds: the server is local; an upload must not hang on it

_hash_lock = threading.Lock()
_hashes: dict[tuple[str, int, int], str] = {}


def file_sha256(path: Path) -> str:
    """A file's sha256, computed once per (path, size, modification time)."""
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    with _hash_lock:
        if key in _hashes:
            return _hashes[key]
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    with _hash_lock:
        _hashes[key] = digest.hexdigest()
    return _hashes[key]


def learned_files() -> dict[str, str]:
    """Every learned file the package ships, by its path in the package."""
    return {
        str(path.relative_to(PACKAGE).as_posix()): file_sha256(path)
        for folder in LEARNED_DIRS
        for path in sorted((PACKAGE / folder).glob("*.json"))
    }


def code_sha256(package: Path = PACKAGE) -> str:
    """One hash over the source that reads documents: each file's path and content. Line endings
    do not count, so a Windows checkout and the Linux image of one commit agree."""
    digest = hashlib.sha256()
    files = {p.relative_to(package).as_posix(): p for p in package.rglob("*.py")}
    for name in sorted(files):
        if name.split("/")[0] not in NOT_READING:
            content = files[name].read_bytes().replace(b"\r\n", b"\n")
            digest.update(f"{name}\0{hashlib.sha256(content).hexdigest()}\n".encode())
    return digest.hexdigest()


@cache
def running_code() -> str:
    """Once per process: a process runs the code it started with, whatever is on disk later."""
    return code_sha256()


def tagger_identity(directory: str) -> dict[str, str]:
    """The files that define a trained tagger. A missing directory is an identity too ("absent"),
    so the extraction fails visibly in the worker rather than matching another model."""
    root = Path(directory)
    files = {name: file_sha256(root / name) for name in TAGGER_FILES if (root / name).is_file()}
    return files or {"absent": str(root.name)}


@cache
def tesseract_identity() -> dict[str, str]:
    """Tesseract's version and language data, the way the pipeline finds it (native, else the
    Docker image). Once per process."""
    from documind.ocr.tesseract import DEFAULT_DOCKER_IMAGE  # noqa: PLC0415

    if shutil.which("tesseract"):
        version = _first_line(["tesseract", "--version"])
        langs = subprocess.run(
            ["tesseract", "--list-langs"], capture_output=True, text=True, check=False, timeout=30
        )
        found = re.search(r'"([^"]+)"', langs.stdout + langs.stderr)
        data = {}
        if found:
            folder = Path(found.group(1))
            data = {p.name: file_sha256(p) for p in sorted(folder.glob("*.traineddata"))}
        return {"tesseract": version, **{f"tessdata/{k}": v for k, v in data.items()}}
    if shutil.which("docker"):
        image = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", DEFAULT_DOCKER_IMAGE],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if image.returncode == 0:
            return {"tesseract_image": image.stdout.strip()}
    return {"tesseract": "unavailable"}


def _first_line(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0].strip() if lines else "unknown"


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "absent"


def ocr_identity(setup: str) -> dict[str, str]:
    engines = setup.split("-w")[0].split("+")
    out = {"setup": setup}
    if "tesseract" in engines:
        out |= tesseract_identity()
    if "rapid" in engines:
        out |= {"rapidocr": _version("rapidocr"), "onnxruntime": _version("onnxruntime")}
    return out


def llm_identity(url: str | None) -> dict[str, str]:
    """The model the LLM server serves now, the prompt and the inference settings."""
    from documind.llm import propose  # noqa: PLC0415

    prompt = hashlib.sha256(
        (
            propose.SYSTEM
            + json.dumps(
                propose.schema({"ids": [], "dates": [], "currencies": [], "amounts": []}),
                sort_keys=True,
            )
        ).encode()
    ).hexdigest()
    out = {"prompt_sha256": prompt, "temperature": "0", "max_tokens": "300"}
    if not url:
        return out | {"model": "no DOCUMIND_LLM_URL"}
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/v1/models", timeout=LLM_TIMEOUT) as r:
            models = json.load(r).get("data") or []
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        logger.warning(
            "LLM model unknown: this extraction will not be reused", extra={"error": str(e)}
        )
        return out | {"model": "unverified", "nonce": uuid.uuid4().hex}
    served = [
        {"id": m.get("id"), "size": (m.get("meta") or {}).get("size"),
         "n_params": (m.get("meta") or {}).get("n_params")}
        for m in models
    ]  # fmt: skip
    return out | {"model": json.dumps(served, sort_keys=True)}


def fingerprint(settings, reread: bool, ocr_setup: str) -> dict:
    """The record that identifies an extraction's output (see the module docstring)."""
    import documind  # noqa: PLC0415
    from documind.extraction.settings import proposer_uses  # noqa: PLC0415
    from documind.pdf import trust  # noqa: PLC0415

    used = {u.name for u in proposer_uses(settings)}
    values = {k: str(v) for k, v in asdict(settings).items() if k != "tagger_path"}
    return {
        "version": FINGERPRINT_VERSION,
        "settings": values,
        "reread": str(reread),
        "pipeline": {
            "documind": documind.__version__,
            "text_layer_check": trust.VERSION,
            "learned": learned_files(),
            "code": running_code(),
            "libraries": {name: _version(name) for name in LIBRARIES},
        },
        "ocr": ocr_identity(ocr_setup),
        "tagger": tagger_identity(settings.tagger_path)
        if "tagger" in used and settings.tagger_path
        else None,
        "llm": llm_identity(os.environ.get("DOCUMIND_LLM_URL")) if "llm" in used else None,
    }


def fingerprint_sha256(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
