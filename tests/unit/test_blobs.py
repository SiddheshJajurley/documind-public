"""The content-addressed blob store (ADR-0011)."""

import hashlib

import pytest

from documind.storage.blobs import BlobStore


def test_bytes_are_stored_under_their_hash_and_read_back(tmp_path) -> None:
    store = BlobStore(tmp_path)
    sha = store.put_bytes(b"invoice bytes")
    assert sha == hashlib.sha256(b"invoice bytes").hexdigest()
    assert store.path(sha) == tmp_path / sha[:2] / sha[2:4] / sha
    assert store.read(sha) == b"invoice bytes" and store.exists(sha)


def test_the_same_bytes_twice_are_one_file(tmp_path) -> None:
    store = BlobStore(tmp_path)
    assert store.put_bytes(b"x") == store.put_bytes(b"x")
    assert len([p for p in tmp_path.rglob("*") if p.is_file()]) == 1


def test_no_temporary_file_is_left_behind_and_delete_works(tmp_path) -> None:
    store = BlobStore(tmp_path)
    sha = store.put_bytes(b"y")
    assert not list(tmp_path.rglob(".incoming-*"))
    store.delete(sha)
    assert not store.exists(sha)


@pytest.mark.parametrize("bad", ["../../etc/passwd", "ABC", "a" * 63])
def test_only_a_sha256_can_name_a_blob(tmp_path, bad: str) -> None:
    with pytest.raises(ValueError):
        BlobStore(tmp_path).path(bad)
