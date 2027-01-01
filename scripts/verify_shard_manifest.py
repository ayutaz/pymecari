#!/usr/bin/env python3
"""Validate a ``pymecari preprocess --workers`` shard manifest.

The regular preprocess command already creates atomic checkpoints and resumes
completed shards.  This small, dependency-free checker is intended for a
cluster job epilogue or a release audit.  It verifies that byte ranges form a
complete ordered partition, that completed parts exist, and, when requested,
that the original input still has the recorded SHA-256 digest.

Examples
--------
``python scripts/verify_shard_manifest.py out.jsonl.parts/manifest.json``

``python scripts/verify_shard_manifest.py out.jsonl.parts/manifest.json \
    --input corpus.jsonl --hash --json``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

STATUSES = {"pending", "running", "done", "stopped", "failed"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _part_sha256(path: Path) -> str:
    """Hash a text part, or an Arrow part directory, deterministically."""
    digest = hashlib.sha256()
    if path.is_dir():
        for child in sorted(path.iterdir(), key=lambda p: p.name):
            if child.is_file():
                digest.update(child.name.encode("utf-8"))
                with child.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        digest.update(chunk)
        return digest.hexdigest()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _error(errors: list[str], message: str) -> None:
    errors.append(message)


def verify(  # noqa: PLR0912, PLR0915 - validation keeps all errors for one report
    manifest_path: Path, input_path: Path | None, *, check_hash: bool
) -> dict[str, Any]:
    errors: list[str] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"manifest": str(manifest_path), "valid": False, "errors": [str(exc)]}
    if not isinstance(manifest, dict):
        return {
            "manifest": str(manifest_path),
            "valid": False,
            "errors": ["manifest is not an object"],
        }

    if manifest.get("pymecari_preprocess_parts") != 1:
        _error(errors, "unsupported pymecari_preprocess_parts version")
    unit = manifest.get("range_unit", "bytes")
    if unit != "bytes":
        _error(errors, f"range_unit={unit!r} is not supported by this checker")
    shards = manifest.get("shards")
    if not isinstance(shards, list) or not shards:
        _error(errors, "manifest has no shards")
        shards = []
    expected = manifest.get("header_end", 0)
    if not isinstance(expected, int) or expected < 0:
        _error(errors, "invalid header_end")
        expected = 0
    for index, shard in enumerate(shards):
        if not isinstance(shard, dict):
            _error(errors, f"shard {index} is not an object")
            continue
        if shard.get("index") != index:
            _error(errors, f"shard {index} has a non-contiguous index")
        start, end = shard.get("start"), shard.get("end")
        if (
            not isinstance(start, int)
            or not isinstance(end, int)
            or start != expected
            or end < start
        ):
            _error(errors, f"shard {index} has invalid range {start!r}..{end!r}")
        else:
            expected = end
        if shard.get("status") not in STATUSES:
            _error(errors, f"shard {index} has invalid status")
        if shard.get("status") == "done":
            part_name = f"part-{index:05d}.jsonl"
            output = manifest_path.parent / part_name
            output_candidates = [output]
            for suffix in ("csv", "tsv", "parquet", "arrow"):
                output_candidates.append(manifest_path.parent / f"part-{index:05d}.{suffix}")
                output_candidates.append(
                    manifest_path.parent / f"part-{index:05d}.{suffix}.parts"
                )
            if not any(p.is_file() or p.is_dir() for p in output_candidates):
                _error(errors, f"completed shard {index} has no output part")
            expected_digest = shard.get("output_sha256")
            if isinstance(expected_digest, str):
                output = next((p for p in output_candidates if p.is_file() or p.is_dir()), None)
                if output is not None and _part_sha256(output) != expected_digest:
                    _error(errors, f"completed shard {index} has a different output SHA-256")

    total = manifest.get("range_size")
    if not isinstance(total, int) or total < 0:
        _error(errors, "invalid range_size")
    elif expected != total:
        _error(errors, f"ranges end at {expected}, expected {total}")

    source = input_path
    if source is None:
        settings = manifest.get("settings")
        if isinstance(settings, dict) and isinstance(settings.get("input"), dict):
            raw = settings["input"].get("path")
            if isinstance(raw, str) and raw != "-":
                source = Path(raw)
    source_info: dict[str, Any] | None = None
    if source is not None:
        try:
            stat = source.stat()
            source_info = {"path": str(source), "size": stat.st_size}
            try:
                if manifest_path.parent.resolve() in source.resolve().parents:
                    _error(errors, "input is inside the manifest parts directory")
            except OSError:
                _error(errors, "cannot resolve input and manifest paths")
            if isinstance(total, int) and stat.st_size != total:
                _error(errors, f"input size {stat.st_size} differs from range_size {total}")
            if check_hash:
                digest = _sha256(source)
                source_info["sha256"] = digest
                recorded = manifest.get("settings", {}).get("input", {}).get("sha256")
                if isinstance(recorded, str) and digest != recorded:
                    _error(errors, "input SHA-256 differs from the manifest")
        except OSError as exc:
            _error(errors, f"cannot inspect input {source}: {exc}")

    done = sum(isinstance(s, dict) and s.get("status") == "done" for s in shards)
    report = {
        "manifest": str(manifest_path),
        "valid": not errors,
        "state": manifest.get("state"),
        "shards": len(shards),
        "done": done,
        "range_size": total,
        "input": source_info,
        "errors": errors,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--input", type=Path, help="input file when the manifest path is not usable here"
    )
    parser.add_argument("--hash", action="store_true", help="recompute the input SHA-256")
    parser.add_argument("--json", action="store_true", dest="as_json", help="print a JSON report")
    args = parser.parse_args(argv)
    report = verify(args.manifest, args.input, check_hash=args.hash)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "valid" if report["valid"] else "invalid"
        print(
            f"{status}: {report['shards']} shards, {report['done']} done, state={report['state']!r}"
        )
        for error in report["errors"]:
            print(f"error: {error}", file=sys.stderr)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
