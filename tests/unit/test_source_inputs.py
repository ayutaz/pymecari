"""Release source, notice and patch evidence must come from the actual archive."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest
from scripts.ci.source_inputs import source_inputs, tree_hash


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    "change",
    [
        "",
        "native/UPSTREAM_COMMIT",
        "third_party/mecari/a.cc",
        "patches/a.patch",
        "licenses/mecari-LICENSE",
        "../a",
        "duplicate",
    ],
)
def test_sdist_matches_reviewed_inputs(tmp_path: Path, change: str) -> None:
    pin = "a" * 40
    files = {
        "native/UPSTREAM_COMMIT": (pin + "\n").encode(),
        "third_party/mecari/a.cc": b"upstream",
        "patches/a.patch": b"patch",
        "licenses/mecari-LICENSE": b"license",
    }
    catalog = {
        "repositories": {"workspace": {"component": {"version": pin}, "notice": _sha(b"license")}},
        "sdist": {
            "upstream": tree_hash({"a.cc": _sha(b"upstream")}),
            "patches": tree_hash({"patches/a.patch": _sha(b"patch")}),
        },
    }
    path = tmp_path / "pymecari-1.tar.gz"
    if change and change != "duplicate":
        files[change] = b"changed"
    with tarfile.open(path, "w:gz") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo("pymecari-1/" + name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
            if change == "duplicate":
                archive.addfile(member, io.BytesIO(data))
    if change:
        with pytest.raises(ValueError, match=r"sdist|source archive member"):
            source_inputs(path, catalog)
    else:
        assert source_inputs(path, catalog)["upstream_file_count"] == 1


def test_checkout_matches_release_patch_manifest():
    root = Path(__file__).resolve().parents[2]
    catalog = json.loads((root / "scripts/ci/native_catalog.json").read_bytes())
    patches = {
        p.relative_to(root).as_posix(): _sha(p.read_bytes())
        for p in (root / "patches").rglob("*.patch")
    }
    assert patches
    assert tree_hash(patches) == catalog["sdist"]["patches"]
    revision = catalog["repositories"]["tenji+"]["component"]["version"]
    assert revision in (root / "patches/0007-tenji-dependency.patch").read_text(encoding="utf-8")
    assert revision in (root / "scripts/compare_tenji.py").read_text(encoding="utf-8")
