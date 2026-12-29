"""Download the small LLMs for Phase 3.4 (docs/PHASE3_DESIGN.md) into var/models/ (not in git).

    python scripts/fetch_models.py            # all
    python scripts/fetch_models.py qwen3.5-2b

Each file is pinned to a Hugging Face commit, downloaded with resume, and its sha256 recorded
in var/models/MANIFEST.json. All three models are Apache-2.0.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "var" / "models"
LOCK = ROOT / "models.lock.json"  # the expected sha256 of each file (Stage 6.5)
PINNED = {
    "qwen3.5-2b": (
        "unsloth/Qwen3.5-2B-GGUF",
        "f6d5376be1edb4d416d56da11e5397a961aca8ae",
        "Qwen3.5-2B-Q4_K_M.gguf",
    ),
    "qwen3.5-0.8b": (
        "unsloth/Qwen3.5-0.8B-GGUF",
        "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0",
        "Qwen3.5-0.8B-Q4_K_M.gguf",
    ),
    "qwen3-4b-2507": (
        "unsloth/Qwen3-4B-Instruct-2507-GGUF",
        "a06e946bb6b655725eafa393f4a9745d460374c9",
        "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    ),
}


def fetch(name: str) -> dict:
    repo, commit, filename = PINNED[name]
    url = f"https://huggingface.co/{repo}/resolve/{commit}/{filename}"
    target = MODELS / filename
    partial = target.with_suffix(".part")
    if not target.exists():
        done = partial.stat().st_size if partial.exists() else 0
        request = urllib.request.Request(url, headers={"Range": f"bytes={done}-"} if done else {})
        started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("ab") as out:
            while chunk := response.read(1 << 20):
                out.write(chunk)
        partial.rename(target)
        print(
            f"{name}: {target.stat().st_size / 1e9:.2f} GB in {time.perf_counter() - started:.0f} s"
        )
    digest = hashlib.sha256()
    with target.open("rb") as f:
        while block := f.read(1 << 24):
            digest.update(block)
    expected = json.loads(LOCK.read_text(encoding="utf-8"))["models"].get(name, {}).get("sha256")
    if expected and digest.hexdigest() != expected:
        # Stage 6.5: a file that is not the one recorded in models.lock.json is never used.
        target.rename(target.with_suffix(".rejected"))
        raise SystemExit(f"{name}: sha256 differs from models.lock.json; moved aside")
    return {"repo": repo, "commit": commit, "file": filename, "sha256": digest.hexdigest()}


def main() -> None:
    MODELS.mkdir(parents=True, exist_ok=True)
    manifest_path = MODELS / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    for name in sys.argv[1:] or list(PINNED):
        manifest[name] = fetch(name)
        manifest_path.write_text(json.dumps(manifest, indent=1))
        print(name, manifest[name]["sha256"][:16], flush=True)


if __name__ == "__main__":
    main()
