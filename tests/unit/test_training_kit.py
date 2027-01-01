"""Ensure the optional Linux tooling archive has a fixed file inventory."""

import hashlib
import json
import tarfile
from pathlib import Path

import pytest
from scripts import prepare_training_tools as kit


def stage(folder):
    source = folder / "bazel-bin/mecari"
    for rel in (*kit.TOOLS, Path("mecari_train_main.runfiles") / kit.ICU):
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    (folder / "pymecari_native").mkdir()
    (folder / "pymecari_native/UPSTREAM_COMMIT").write_bytes(
        (kit.ROOT / "native/UPSTREAM_COMMIT").read_bytes()
    )
    (folder / "LICENSE").write_bytes(b"license")
    root = folder / "tools"
    kit.prepare(folder, root)
    return root


def test_reproducible_kit(tmp_path):
    directory = stage(tmp_path)
    manifest = json.loads((directory / "tools.json").read_bytes())
    assert manifest["format"] == "pymecari-training-kit-v1"
    assert manifest["icu_sha256"] == hashlib.sha256(b"fixture").hexdigest()
    archive = tmp_path / "tools.tar.gz"
    digest = kit.pack(directory, archive)
    assert digest == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert (tmp_path / "tools.tar.gz.sha256").read_text() == f"{digest}  tools.tar.gz\n"
    assert kit.pack(directory, tmp_path / "repeat.tar.gz") == digest
    with tarfile.open(archive) as bundle:
        members = bundle.getmembers()
        assert all(item.isfile() and item.name.startswith("pymecari-training/") for item in members)
        executables = {Path(item.name).name for item in members if item.mode & 0o111}
        assert executables == {Path(tool).name for tool in kit.TOOLS}
    with pytest.raises(FileExistsError):
        kit.pack(directory, archive)


def test_kit_inventory(tmp_path):
    directory = stage(tmp_path)
    (directory / "candidate.bin").write_bytes(b"forbidden")
    with pytest.raises(ValueError, match="unexpected"):
        kit.pack(directory, tmp_path / "tools.tar.gz")
