"""Sprint 1, S1: the restore drill's file check reads a backup's blobs.tar.gz and finds every
file the restored database refers to, intact (production had no documents when the drill was
first run, so this is where the check is exercised)."""

import hashlib
import importlib.util
import io
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("restore_drill", ROOT / "scripts/restore_drill.py")
drill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drill)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive(path: Path, files: dict[str, bytes]) -> Path:
    """A blobs.tar.gz as backup.sh writes it: blobs/<aa>/<bb>/<sha256>."""
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"blobs/{name[:2]}/{name[2:4]}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def test_every_referenced_file_present_and_intact_passes(tmp_path) -> None:
    a, b = b"invoice one", b"page image"
    path = archive(tmp_path / "blobs.tar.gz", {sha(a): a, sha(b): b})
    result = drill.check_files(path, {sha(a), sha(b)})
    assert result == {"referenced": 2, "present": 2, "missing": [], "corrupt": [],
                      "extra_in_archive": 0}  # fmt: skip


def test_a_missing_a_corrupt_and_an_extra_file_are_each_reported(tmp_path) -> None:
    kept, lost, damaged, extra = b"kept", b"lost", b"damaged", b"uploaded after the dump"
    path = archive(
        tmp_path / "blobs.tar.gz",
        {sha(kept): kept, sha(damaged): b"bit rot", sha(extra): extra},
    )
    result = drill.check_files(path, {sha(kept), sha(lost), sha(damaged)})
    assert result["present"] == 1
    assert result["missing"] == [sha(lost)]
    assert result["corrupt"] == [sha(damaged)]
    assert result["extra_in_archive"] == 1  # harmless: not referenced by the restored database


# --- verify_prod's backup check -------------------------------------------------------------

vspec = importlib.util.spec_from_file_location("verify_prod", ROOT / "scripts/verify_prod.py")
verify = importlib.util.module_from_spec(vspec)
vspec.loader.exec_module(verify)
NOW = 1_763_136_000.0  # 2025-11-14T16:00:00Z


def test_verify_prod_passes_a_fresh_backup_and_fails_a_stale_or_failed_one(tmp_path) -> None:
    assert not verify.backup_fresh(tmp_path, NOW)  # never backed up
    (tmp_path / "LAST_OK").write_text("2025-11-14T02:30:00Z\n")
    assert verify.backup_fresh(tmp_path, NOW)
    assert not verify.backup_fresh(tmp_path, NOW + 27 * 3600)  # 40 hours later
    (tmp_path / "LAST_ERROR").write_text("2025-11-14T03:00:00Z\n")
    assert not verify.backup_fresh(tmp_path, NOW)  # a failure since


def test_restore_drill_reports_row_deletions_without_misclassifying_backup() -> None:
    restored = {"documents": 5, "extractions": 7, "review_events": 9, "users": 2}
    live = {"documents": 3, "extractions": 6, "review_events": 10, "users": 2}
    assert drill.row_deltas(restored, live) == {
        "documents": -2,
        "extractions": -1,
        "review_events": 1,
        "users": 0,
    }
