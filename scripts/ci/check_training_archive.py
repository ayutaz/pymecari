"""Check the separate Linux kit before executing it or attaching it to a release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import platform
import subprocess
import tarfile
from pathlib import Path

from ..prepare_training_tools import ICU, ROOT, TOOLS

ARM = "pymecari-training-linux-aarch64.tar.gz"
X86 = "pymecari-training-linux-x86_64.tar.gz"
ARCHIVE = ARM if platform.machine().lower() in {"aarch64", "arm64"} else X86
PREFIX = "pymecari-training/"
LIMITS = {"GLIBC": (2, 27), "GLIBCXX": (3, 4, 21), "CXXABI": (1, 3, 11)}
LIBRARIES = {
    "libpthread.so.0",
    "libdl.so.2",
    "libm.so.6",
    "libstdc++.so.6",
    "libgcc_s.so.1",
    "libc.so.6",
}


def runtime(text: str, *, arm: bool = False) -> dict:
    libraries = LIBRARIES | {"ld-linux-aarch64.so.1"} if arm else LIBRARIES
    interpreter = "/lib/ld-linux-aarch64.so.1" if arm else "/lib64/ld-linux-x86-64.so.2"
    limits = {**LIMITS, "GLIBC": (2, 38), "GLIBCXX": (3, 4, 31)} if arm else LIMITS
    imports = sorted(re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", text))
    if not imports or set(imports) - libraries:
        raise ValueError(f"review training kit imports: {imports}")
    if f"[Requesting program interpreter: {interpreter}]" not in text:
        raise ValueError("unexpected Linux interpreter")
    versions = {}
    for group, limit in limits.items():
        found = re.findall(rf"Name: {group}_([0-9.]+)", text)
        if not found:
            raise ValueError(f"missing {group} version information")
        highest = max(tuple(map(int, v.split("."))) for v in found)
        if highest > limit:
            raise ValueError(f"review increased {group} requirement: {highest}")
        versions[group] = ".".join(map(str, highest))
    return {"imports": imports, "required_symbols": versions}


def verify(archive: Path, output: Path) -> dict:
    if archive.name not in (ARM, X86):
        raise ValueError("unexpected training archive name")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if (
        archive.with_name(archive.name + ".sha256").read_bytes()
        != f"{digest}  {archive.name}\n".encode()
    ):
        raise ValueError("training kit checksum mismatch")
    notices = {"LICENSE", "THIRD_PARTY_NOTICES.md"}
    notices.update(f"licenses/{f.name}" for f in (ROOT / "licenses").iterdir() if f.is_file())
    tools = {f"bin/{Path(key).name}" for key in TOOLS}
    expected = notices | tools | {"tools.json", "runfiles/" + ICU.as_posix()}
    output.mkdir()
    hashes = {}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix(PREFIX)
            if (
                name == member.name
                or name not in expected
                or name in hashes
                or not member.isfile()
                or member.mode != (0o755 if name in tools else 0o644)
            ):
                raise ValueError("unexpected training kit member or mode")
            stream = tar.extractfile(member)
            assert stream is not None
            content = stream.read()
            if name in notices and content != (ROOT / name).read_bytes():
                raise ValueError(f"training kit notice mismatch: {name}")
            hashes[name] = hashlib.sha256(content).hexdigest()
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            target.chmod(member.mode)
    if hashes.keys() != expected:
        raise ValueError("incomplete training kit")
    # check_training.py also checks the pinned ICU bytes and the tool manifest
    # when invoking the installed CLI, before it executes either tool.
    dependencies = {}
    for tool in sorted(tools):
        result = subprocess.check_output(
            ["readelf", "-W", "-l", "-d", "--version-info", str(output / tool)],
            text=True,
            env={**os.environ, "LC_ALL": "C"},
        )
        dependencies[tool] = runtime(result, arm=archive.name == ARM)
    return {"archive": archive.name, "sha256": digest, "members": hashes, "runtime": dependencies}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.directory / ARCHIVE, args.directory / PREFIX)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(report["sha256"], report["runtime"])


if __name__ == "__main__":
    main()
