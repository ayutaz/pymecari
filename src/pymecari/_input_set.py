"""Deterministic expansion and identity for an ordered preprocess input set."""

from __future__ import annotations

import glob
import hashlib
from pathlib import Path
from typing import Any

__all__ = ["InputSetError", "expand_inputs", "identities"]


class InputSetError(ValueError):
    """The requested input set is empty, ambiguous, or contains duplicates."""


def expand_inputs(primary: str | Path, extras: list[str] | None = None) -> tuple[Path, ...]:
    """Return primary followed by each extra path/glob in deterministic order."""
    if str(primary) == "-":
        raise InputSetError("multiple inputs cannot use stdin")
    paths = [Path(primary)]
    for value in extras or []:
        matches = sorted(Path(p) for p in glob.glob(value))
        if not matches:
            matches = [Path(value)]
        paths.extend(matches)
    seen: set[Path] = set()
    seen_files: set[tuple[int, int]] = set()
    result: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            raise InputSetError(f"duplicate input file: {path}")
        if not path.is_file():
            raise InputSetError(f"input file does not exist or is not a file: {path}")
        stat = path.stat()
        file_id = (int(getattr(stat, "st_dev", 0)), int(getattr(stat, "st_ino", 0)))
        if file_id != (0, 0) and file_id in seen_files:
            raise InputSetError(f"duplicate or hard-linked input file: {path}")
        seen.add(resolved)
        seen_files.add(file_id)
        result.append(path)
    return tuple(result)


def identities(paths: tuple[Path, ...]) -> list[dict[str, Any]]:
    """Capture ordered path, size, mtime and content identities for a checkpoint manifest."""
    out: list[dict[str, Any]] = []
    for path in paths:
        stat = path.stat()
        if not path.is_file():
            raise InputSetError(f"{path} is not a regular file; use - for stdin")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = path.stat()
        if stat.st_size != after.st_size or stat.st_mtime_ns != after.st_mtime_ns:
            raise InputSetError(f"{path} changed while computing its digest")
        out.append(
            {
                "path": str(path.resolve()),
                "size": stat.st_size,
                "sha256": digest,
                "mtime_ns": stat.st_mtime_ns,
            }
        )
    return out
