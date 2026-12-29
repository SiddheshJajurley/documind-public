"""Download the public datasets into var/datasets/ and check them against the records in
eval/datasets/*/dataset.yaml (ADR-0021, ADR-0045). The data is never in Git: a new machine runs
this once.

    python scripts/fetch_datasets.py              # what bench-real needs (CORD dev/test, FATURA)
    python scripts/fetch_datasets.py --train      # also CORD's train split (1.8 GB), for Phase 5

Then `python scripts/make_bench_real.py` rebuilds bench-real byte for byte: its test manifest then
matches eval/manifests/FROZEN (the build checks it).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "var" / "datasets"
CORD = "https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/7f0115a4b758a71d6473b8d085751692da2fef98/data/"
# (target, url, sha256 or None when only the size is recorded, bytes)
FILES = [
    ("cord-v2/validation.parquet", CORD + "validation-00000-of-00001-cc3c5779fe22e8ca.parquet",
     "0d0f6dac11fdcc549de2746aa9f53136a3bc22a2a1aff2b0b847f7622ad60c15", 242080800),
    ("cord-v2/test.parquet", CORD + "test-00000-of-00001-9c204eb3f4e11791.parquet",
     "51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7", 234202795),
    ("fatura/FATURA2.zip", "https://zenodo.org/records/10371464/files/FATURA2.zip?download=1",
     "984e3812b8b7c632e668a2dd92afab5ae44631face24efe53e543910e5fca474", 690717658),
]  # fmt: skip
TRAIN = [
    (f"cord-v2/train-{k}.parquet", CORD + name, sha, size)
    for k, (name, sha, size) in enumerate(
        [
            ("train-00000-of-00004-b4aaeceff1d90ecb.parquet",
             "da3994eee1bf9bd3c57f0d53a72c3a6812c8696c5ba26245987949ddf73483cc", 490224630),
            ("train-00001-of-00004-7dbbe248962764c5.parquet",
             "cce4def16a0d6a6c75f80be712f7494c56c318a8829b712f5c62650155c9e58e", 441418432),
            ("train-00002-of-00004-688fe1305a55e5cc.parquet",
             "591e2db8fe8b1d364b054f46e8c375b7f00e72578914ba46a573b6858162cab2", 443802181),
            ("train-00003-of-00004-2d0cd200555ed7fd.parquet",
             "1ffd9de8d6fbcee7630fd4cdfedff05b9b7fabc0fae4fc17557c5fe7cf178748", 455555434),
        ]
    )
]  # fmt: skip


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 22):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(target: str, url: str, expected: str | None) -> bool:
    path = DATA / target
    if path.exists() and (expected is None or sha256(path) == expected):
        print(f"ok (already here)  {target}")
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    print(f"downloading        {target}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
    if expected is not None and sha256(partial) != expected:
        print(f"CHECKSUM MISMATCH  {target}: kept as {partial.name}, not used", file=sys.stderr)
        return False
    partial.replace(path)
    print(f"ok                 {target}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true", help="also CORD's train split (Phase 5)")
    args = parser.parse_args()
    files = FILES + (TRAIN if args.train else [])
    total = sum(size for *_, size in files) / 1e9
    print(f"{len(files)} files, about {total:.1f} GB, into {DATA.relative_to(ROOT)} (CC BY 4.0)")
    ok = all([fetch(target, url, expected) for target, url, expected, _ in files])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
