"""Cluster-side validation for the dependency-free shard manifest checker."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts import verify_shard_manifest


def _write_run(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "input.jsonl"
    source.write_text('{"text":"a"}\n{"text":"b"}\n', encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    parts = tmp_path / "output.jsonl.parts"
    parts.mkdir()
    (parts / "part-00000.jsonl").write_text('{"text":"a"}\n', encoding="utf-8")
    (parts / "part-00001.jsonl").write_text('{"text":"b"}\n', encoding="utf-8")
    part_digests = [
        verify_shard_manifest._part_sha256(parts / "part-00000.jsonl"),
        verify_shard_manifest._part_sha256(parts / "part-00001.jsonl"),
    ]
    manifest = {
        "pymecari_preprocess_parts": 1,
        "range_unit": "bytes",
        "range_size": source.stat().st_size,
        "header_end": 0,
        "state": "merged",
        "settings": {
            "input": {"path": str(source), "size": source.stat().st_size, "sha256": digest}
        },
        "shards": [
            {
                "index": 0,
                "start": 0,
                "end": 12,
                "status": "done",
                "output_sha256": part_digests[0],
            },
            {
                "index": 1,
                "start": 12,
                "end": source.stat().st_size,
                "status": "done",
                "output_sha256": part_digests[1],
            },
        ],
    }
    path = parts / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, source


def test_manifest_validates_ranges_parts_and_source_digest(tmp_path: Path) -> None:
    manifest, source = _write_run(tmp_path)
    report = verify_shard_manifest.verify(manifest, source, check_hash=True)
    assert report["valid"] is True
    assert report["done"] == 2


def test_manifest_rejects_changed_input(tmp_path: Path) -> None:
    manifest, source = _write_run(tmp_path)
    source.write_text(source.read_text(encoding="utf-8") + '{"text":"c"}\n', encoding="utf-8")
    report = verify_shard_manifest.verify(manifest, source, check_hash=True)
    assert report["valid"] is False
    assert any("size" in error or "SHA-256" in error for error in report["errors"])


def test_manifest_rejects_same_size_corruption(tmp_path: Path) -> None:
    manifest, _ = _write_run(tmp_path)
    part = manifest.parent / "part-00000.jsonl"
    original = part.read_bytes()
    part.write_bytes(bytes((original[0] ^ 1,)) + original[1:])
    report = verify_shard_manifest.verify(manifest, None, check_hash=False)
    assert report["valid"] is False
    assert any("SHA-256" in error for error in report["errors"])


def test_manifest_rejects_input_inside_parts_directory(tmp_path: Path) -> None:
    manifest, source = _write_run(tmp_path)
    nested = manifest.parent / "input.jsonl"
    nested.write_bytes(source.read_bytes())
    report = verify_shard_manifest.verify(manifest, nested, check_hash=False)
    assert report["valid"] is False
    assert any("inside" in error for error in report["errors"])
