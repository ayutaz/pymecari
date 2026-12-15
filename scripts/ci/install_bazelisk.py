#!/usr/bin/env python3
"""Install a pinned, SHA256-verified Bazelisk when ``bazelisk`` is not already on PATH.

GitHub-hosted macOS / Windows / Ubuntu images ship Bazelisk, but the manylinux
containers do not. The binary is placed in --dest and the directory is appended to
$GITHUB_PATH. Bazel itself is then selected by build/ws/.bazelversion (9.x).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import stat
import sys
import urllib.request
from pathlib import Path

VERSION = "v1.31.0"
# Digests from the GitHub release asset metadata of bazelbuild/bazelisk@v1.31.0.
ASSETS = {
    ("linux", "amd64"): (
        "bazelisk-linux-amd64",
        "37c6c243a5a0d2cb6a16a74012c108c47ae9eb5c0455251881e66e7f393a4ce1",
    ),
    ("linux", "arm64"): (
        "bazelisk-linux-arm64",
        "202bd85dfd6b427187ffa0cf4892dbae7796ddd37a66f69c75519260492c4aaf",
    ),
    ("darwin", "amd64"): (
        "bazelisk-darwin-amd64",
        "27d346ae674aed387a9b6b8f3b6ebd2aca43af9cf0f751b9544def0c95aeda67",
    ),
    ("darwin", "arm64"): (
        "bazelisk-darwin-arm64",
        "c3e737c6728970d967a9b0a06d1314fe1b829224f13ffc2360b9b97dae8db0d8",
    ),
    ("windows", "amd64"): (
        "bazelisk-windows-amd64.exe",
        "19ec714cfaae7bffbf9379c4f19cf7f7b22fce7f2573950f6815cb0da977e398",
    ),
    ("windows", "arm64"): (
        "bazelisk-windows-arm64.exe",
        "4fb1de3f6e66c88a33d7eb119350d32c229f058f6e50580891670781359d0e93",
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument(
        "--force", action="store_true", help="install even if bazelisk is already on PATH"
    )
    args = ap.parse_args()

    existing = shutil.which("bazelisk")
    if existing and not args.force:
        print(f"bazelisk already available: {existing}")
        return 0

    osname = {"linux": "linux", "darwin": "darwin", "win32": "windows"}[sys.platform]
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if arch is None or (osname, arch) not in ASSETS:
        raise SystemExit(f"no pinned bazelisk for {osname}/{machine}")
    asset, sha256 = ASSETS[(osname, arch)]
    url = f"https://github.com/bazelbuild/bazelisk/releases/download/{VERSION}/{asset}"
    print(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "pymecari-ci"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    actual = hashlib.sha256(data).hexdigest()
    if actual != sha256:
        raise SystemExit(f"bazelisk sha256 mismatch: expected {sha256}, got {actual}")

    args.dest.mkdir(parents=True, exist_ok=True)
    target = args.dest / ("bazelisk.exe" if osname == "windows" else "bazelisk")
    target.write_bytes(data)
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"installed {target}")
    gh_path = os.environ.get("GITHUB_PATH")
    if gh_path:
        with open(gh_path, "a", encoding="utf-8") as f:
            f.write(f"{args.dest.resolve()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
