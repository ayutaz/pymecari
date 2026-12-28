#!/usr/bin/env python3
"""Inspect pymecari wheel and sdist archives without extracting them.

This is an archive inventory and policy check.  It does not claim to be an
SBOM: native dependencies resolved by Bazel and statically linked components
need a separate toolchain report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
import zipfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from email.parser import Parser
from pathlib import Path

PRIVATE_PATH = re.compile(r"(?:^|[/\\])(?:Users|home|private|\.cache)(?:[/\\]|$)", re.I)
MODEL_FILE = re.compile(r"(?:^|[/\\])[^/\\]+\.bin(?:\.xz)?$", re.I)
NATIVE_FILE = re.compile(r"(?:^|[/\\]).*\.(?:so(?:\.[0-9]+)*|dylib|dll|pyd)$", re.I)


@dataclass(frozen=True)
class ArtifactReport:
    name: str
    kind: str
    size: int
    sha256: str
    files: tuple[str, ...]
    total_member_bytes: int
    metadata: dict[str, str]
    tags: tuple[str, ...]
    forbidden: tuple[str, ...]
    warnings: tuple[str, ...]
    sbom_scope: str

    @property
    def ok(self) -> bool:
        return not self.forbidden


def _digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _safe_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    return (
        not normalized.startswith("/")
        and not normalized.startswith("../")
        and "/../" not in f"/{normalized}/"
        and not PRIVATE_PATH.search(normalized)
    )


def _policy_issues(names: Iterable[str], *, kind: str) -> tuple[list[str], list[str]]:
    forbidden: list[str] = []
    warnings: list[str] = []
    for name in names:
        normalized = name.replace("\\", "/")
        if not _safe_name(normalized):
            forbidden.append(f"unsafe member path: {name}")
        # `native/BUILD` is a source file and is valid in an sdist.  Only
        # directory components named build/dist/wheelhouse/.git are policy
        # violations.  Archive directory entries are metadata, not files.
        components = normalized.rstrip("/").split("/")
        parent_components = {component.casefold() for component in components[:-1]}
        if parent_components & {"build", "dist", "wheelhouse", ".git"}:
            forbidden.append(f"build/private artifact path: {name}")
        if normalized.endswith("/"):
            continue
        if MODEL_FILE.search(normalized):
            forbidden.append(f"model binary must not be bundled: {name}")
        if normalized.endswith(".pyc") or "/__pycache__" in normalized:
            forbidden.append(f"generated Python bytecode: {name}")
        if kind == "sdist" and NATIVE_FILE.search(normalized):
            forbidden.append(f"prebuilt native artifact in sdist: {name}")
    if kind == "wheel" and not any(
        name.endswith(".dist-info/LICENSE") or name.endswith("LICENSE") for name in names
    ):
        warnings.append("no LICENSE member found; inspect license-files metadata")
    return forbidden, warnings


def _wheel(path: Path) -> tuple[list[str], int, dict[str, str], tuple[str, ...]]:
    with zipfile.ZipFile(path) as archive:
        names = [info.filename for info in archive.infolist()]
        total = sum(info.file_size for info in archive.infolist())
        dist_info = next(
            (n.rsplit("/", 1)[0] for n in names if n.endswith(".dist-info/METADATA")), None
        )
        metadata: dict[str, str] = {}
        tags: tuple[str, ...] = ()
        if dist_info:
            raw = archive.read(f"{dist_info}/METADATA").decode("utf-8", "replace")
            message = Parser().parsestr(raw)
            metadata = {
                key.lower(): value
                for key, value in message.items()
                if key.lower()
                in {"name", "version", "requires-python", "license", "license-expression"}
            }
            wheel_name = f"{dist_info}/WHEEL"
            if wheel_name in names:
                wheel_text = archive.read(wheel_name).decode("utf-8", "replace")
                tags = tuple(
                    line.split(":", 1)[1].strip()
                    for line in wheel_text.splitlines()
                    if line.startswith("Tag:")
                )
        return names, total, metadata, tags


def _sdist(path: Path) -> tuple[list[str], int, dict[str, str], tuple[str, ...]]:
    names: list[str] = []
    total = 0
    metadata: dict[str, str] = {}
    with tarfile.open(path, mode="r:*") as archive:
        for member in archive:
            names.append(member.name)
            if member.isfile():
                total += member.size
            if (
                member.name.count("/") == 1
                and member.name.endswith("/PKG-INFO")
                and member.isfile()
            ):
                fileobj = archive.extractfile(member)
                if fileobj is not None:
                    message = Parser().parsestr(
                        fileobj.read(2 * 1024 * 1024).decode("utf-8", "replace")
                    )
                    metadata = {
                        key.lower(): value
                        for key, value in message.items()
                        if key.lower()
                        in {"name", "version", "requires-python", "license", "license-expression"}
                    }
    return names, total, metadata, ()


def inspect_artifact(path: Path) -> ArtifactReport:
    if not path.is_file():
        raise ValueError(f"not a regular file: {path}")
    if path.name.endswith(".whl"):
        kind = "wheel"
        names, total, metadata, tags = _wheel(path)
    elif (
        path.name.endswith(".tar.gz")
        or path.name.endswith(".tar.bz2")
        or path.name.endswith(".tar.xz")
    ):
        kind = "sdist"
        names, total, metadata, tags = _sdist(path)
    else:
        raise ValueError(f"unsupported distribution archive: {path.name}")
    size, sha256 = _digest(path)
    forbidden, warnings = _policy_issues(names, kind=kind)
    return ArtifactReport(
        name=path.name,
        kind=kind,
        size=size,
        sha256=sha256,
        files=tuple(sorted(names)),
        total_member_bytes=total,
        metadata=metadata,
        tags=tags,
        forbidden=tuple(sorted(set(forbidden))),
        warnings=tuple(sorted(set(warnings))),
        sbom_scope="Python archive inventory only; native/Bazel dependency graph not included",
    )


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path", type=Path, help="one archive or a directory containing wheel/sdist files"
    )
    parser.add_argument("--source-sha", help="full revision from the build provenance")
    parser.add_argument("--output", type=Path, help="write JSON report")
    parser.add_argument(
        "--allow-forbidden", action="store_true", help="report policy findings but return success"
    )
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    path = args.path.resolve()
    paths = sorted(path.glob("*.whl")) + sorted(path.glob("*.tar.gz")) if path.is_dir() else [path]
    if not paths:
        print("no distribution archives found", file=sys.stderr)
        return 2
    try:
        reports = [inspect_artifact(item) for item in paths]
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(f"artifact audit: {exc}", file=sys.stderr)
        return 2
    result = {
        "schema_version": 1,
        "artifacts": [asdict(report) for report in reports],
        "sbom_note": reports[0].sbom_scope,
    }
    if args.source_sha:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", args.source_sha):
            print("invalid source SHA", file=sys.stderr)
            return 2
        result["source_sha"] = args.source_sha.lower()
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if args.allow_forbidden or all(report.ok for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
