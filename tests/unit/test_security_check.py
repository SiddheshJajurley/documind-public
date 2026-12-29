"""Stage 6.5 (ADR-0043): the parts of scripts/security_check.py that need no network: licence
judgement against ADR-0019, the model-file check, and the image pins."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("security_check", ROOT / "scripts/security_check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_licences_are_judged_by_the_policy() -> None:
    judge = check.judge_licence
    assert judge("MIT") == "allowed"
    assert judge("BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0") == "allowed"
    assert judge("Apache-2.0 OR GPL-2.0-only") == "allowed"  # we may take the Apache option
    assert judge("MIT AND GPL-3.0-only") == "forbidden"  # nothing avoids the GPL part
    assert judge("LGPL-3.0-only") == "library_only"
    assert judge("MPL-2.0 AND MIT") == "library_only"
    assert judge("AGPL-3.0-or-later") == "forbidden"
    assert judge(None) == "unknown"
    assert judge("Some Custom Licence") == "unknown"


def test_classifier_names_become_spdx() -> None:
    component = {
        "licenses": [
            {"license": {"name": "License :: OSI Approved :: BSD License"}},
            {"license": {"name": "License :: OSI Approved"}},
        ]
    }
    assert check.licence_of(component) == "BSD-3-Clause"


def test_a_changed_model_file_is_caught(tmp_path, monkeypatch) -> None:
    (tmp_path / "var" / "models").mkdir(parents=True)
    (tmp_path / "var" / "models" / "m.gguf").write_bytes(b"the real weights")
    import hashlib

    good = hashlib.sha256(b"the real weights").hexdigest()
    lock = {
        "models": {
            "m": {"file": "m.gguf", "sha256": good},
            "n": {"file": "n.gguf", "sha256": "0" * 64},
        }
    }
    (tmp_path / "models.lock.json").write_text(json.dumps(lock))
    monkeypatch.setattr(check, "ROOT", tmp_path)
    assert check.models() == [
        {"model": "m", "status": "ok", "file": "m.gguf"},
        {"model": "n", "status": "absent"},
    ]
    (tmp_path / "var" / "models" / "m.gguf").write_bytes(b"swapped weights")
    assert check.models()[0]["status"] == "MISMATCH"


def test_every_production_image_is_pinned_by_digest() -> None:
    pins = check.image_pins()
    assert pins and all(p["pinned"] for p in pins), [p for p in pins if not p["pinned"]]


def test_a_build_stage_is_not_an_image_but_an_unpinned_one_still_counts() -> None:
    text = (
        "FROM ubuntu@sha256:aa AS build\nCOPY --from=tools:latest /x /x\n"
        "FROM debian:13\nCOPY --from=build /opt /opt\n"
    )
    assert check.image_refs(text) == ["ubuntu@sha256:aa", "tools:latest", "debian:13"]
