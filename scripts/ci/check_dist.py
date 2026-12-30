#!/usr/bin/env python3
"""Verify the full set of release artifacts (wheels + sdist) before publishing.

  * one sdist and one wheel per required platform
  * every artifact has the same version; with --tag vX.Y.Z it must equal X.Y.Z
  * wheel METADATA: Name=pymecari, Requires-Python allows 3.11 .. 3.15, a license
    field, a summary; wheel tags py3-none-<platform>, Root-Is-Purelib false
  * the sdist carries no prebuilt native library
  * --write-sha256sums FILE writes ``<sha256>  <name>`` lines for every artifact

Requires ``packaging`` (scripts/ci/requirements-release.txt).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import tarfile
import zipfile
from email.parser import Parser
from pathlib import Path

from packaging.specifiers import SpecifierSet
from packaging.utils import parse_sdist_filename, parse_wheel_filename
from packaging.version import Version

# label -> platform tag regex. The manylinux glibc level and the macOS deployment target
# are not fixed here (they follow the toolchain chosen in build-wheels.yml).
REQUIRED_PLATFORMS = {
    "linux-x86_64": r"manylinux_2_\d+_x86_64",
    "linux-aarch64": r"manylinux_2_\d+_aarch64",
    "macos-arm64": r"macosx_\d+_\d+_arm64",
    "macos-x86_64": r"macosx_\d+_\d+_x86_64",
    "windows-x64": r"win_amd64",
    "windows-arm64": r"win_arm64",
}
SUPPORTED_PYTHONS = ("3.11", "3.12", "3.13", "3.14", "3.15")


def read_metadata(text: str) -> dict[str, list[str]]:
    msg = Parser().parsestr(text)
    out: dict[str, list[str]] = {}
    for k, v in msg.items():
        out.setdefault(k, []).append(v)
    return out


def description(text: str, label: str, errors: list[str]) -> str:
    """Relative links in the project description resolve against PyPI, not GitHub."""
    body = Parser().parsestr(text).get_payload().replace("\r\n", "\n").strip()
    if not body:
        errors.append(f"{label}: empty project description")
    for target in re.findall(r"\]\(\s*<?([^\s>)]+)|^\[[^\]]+\]:\s*<?([^\s>]+)", body, re.M):
        href = target[0] or target[1]
        if not href.startswith(("https://", "http://", "mailto:", "#")):
            errors.append(f"{label}: relative project link {href!r}")
    return body


def check_metadata(label: str, meta: dict[str, list[str]], errors: list[str]) -> None:
    name = (meta.get("Name") or [""])[0]
    if name.lower() != "pymecari":
        errors.append(f"{label}: Name is {name!r}")
    if not meta.get("Summary"):
        errors.append(f"{label}: Summary is missing")
    if not (meta.get("License-Expression") or meta.get("License")):
        errors.append(f"{label}: neither License-Expression nor License is set")
    rp = (meta.get("Requires-Python") or [""])[0]
    if not rp:
        errors.append(f"{label}: Requires-Python is missing")
    else:
        spec = SpecifierSet(rp)
        rejected = [v for v in SUPPORTED_PYTHONS if not spec.contains(Version(v))]
        if rejected:
            errors.append(
                f"{label}: Requires-Python {rp!r} rejects supported version(s) {rejected}"
            )
    mv = (meta.get("Metadata-Version") or ["0"])[0]
    if Version(mv) < Version("2.1"):
        errors.append(f"{label}: Metadata-Version {mv} is older than 2.1")


def release_set_errors(names: list[str]) -> list[str]:
    """Require a single version and one archive for each release target."""
    errors = []
    seen: set[str] = set()
    versions = set()
    for name in names:
        if name.endswith(".whl"):
            project, version, _, tags = parse_wheel_filename(name)
            labels = [
                label
                for label, pattern in REQUIRED_PLATFORMS.items()
                if tags
                and all(
                    re.fullmatch(pattern, tag.platform)
                    and (tag.interpreter, tag.abi) == ("py3", "none")
                    for tag in tags
                )
            ]
            if len(labels) != 1:
                errors.append(f"unexpected or mixed wheel tags: {name}")
                continue
            label = labels[0]
        elif name.endswith(".tar.gz"):
            project, version = parse_sdist_filename(name)
            label = "sdist"
        else:
            errors.append(f"unexpected archive: {name}")
            continue
        versions.add(version)
        if project != "pymecari":
            errors.append(f"unexpected distribution: {name}")
        if label in seen:
            errors.append(f"duplicate archive for {label}")
        seen.add(label)
    for label in [*REQUIRED_PLATFORMS, "sdist"]:
        if label not in seen:
            errors.append(f"missing archive for {label}")
    if len(versions) != 1:
        errors.append("expected exactly one distribution version")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("dist", type=Path)
    ap.add_argument("--tag", default="", help="git tag (e.g. v0.1.0); the version must match")
    ap.add_argument("--write-sha256sums", type=Path)
    args = ap.parse_args()

    errors: list[str] = []
    wheels = sorted(args.dist.glob("*.whl"))
    sdists = sorted(args.dist.glob("*.tar.gz"))
    others = sorted(
        p for p in args.dist.iterdir() if p.is_file() and p not in wheels and p not in sdists
    )
    if others:
        errors.append(f"unexpected files in {args.dist}: {[p.name for p in others]}")

    versions: set[Version] = set()
    errors.extend(release_set_errors([p.name for p in wheels + sdists]))
    descriptions = set()
    for w in wheels:
        _name, ver, _build, _tags = parse_wheel_filename(w.name)
        versions.add(ver)
        with zipfile.ZipFile(w) as zf:
            meta_name = next(
                (n for n in zf.namelist() if re.match(r"^[^/]+\.dist-info/METADATA$", n)), None
            )
            wheel_name = next(
                (n for n in zf.namelist() if re.match(r"^[^/]+\.dist-info/WHEEL$", n)), None
            )
            if not meta_name or not wheel_name:
                errors.append(f"{w.name}: METADATA or WHEEL missing")
                continue
            raw = zf.read(meta_name).decode("utf-8")
            descriptions.add(description(raw, w.name, errors))
            meta = read_metadata(raw)
            check_metadata(w.name, meta, errors)
            if not meta.get("Version") or Version(meta["Version"][0]) != ver:
                errors.append(f"{w.name}: METADATA version does not match filename")
            wheel_meta = read_metadata(zf.read(wheel_name).decode("utf-8"))
            if (wheel_meta.get("Root-Is-Purelib") or [""])[0].strip().lower() != "false":
                errors.append(f"{w.name}: Root-Is-Purelib is not false")

    for s in sdists:
        _name, ver = parse_sdist_filename(s.name)
        versions.add(ver)
        with tarfile.open(s) as tf:
            members = tf.getnames()
            pkg_info = next(
                (m for m in members if m.count("/") == 1 and m.endswith("/PKG-INFO")), None
            )
            if not pkg_info:
                errors.append(f"{s.name}: PKG-INFO missing")
            else:
                f = tf.extractfile(pkg_info)
                assert f is not None
                raw = f.read().decode("utf-8")
                descriptions.add(description(raw, s.name, errors))
                meta = read_metadata(raw)
                check_metadata(s.name, meta, errors)
                if not meta.get("Version") or Version(meta["Version"][0]) != ver:
                    errors.append(f"{s.name}: PKG-INFO version does not match filename")
            binaries = [m for m in members if re.search(r"mecari_capi\.(so|dylib|dll)$", m)]
            if binaries:
                errors.append(f"{s.name}: contains prebuilt native libraries {binaries}")

    if len(descriptions) > 1:
        errors.append("project descriptions disagree across archives")
    if len(versions) != 1:
        errors.append(f"artifacts disagree on the version: {sorted(map(str, versions))}")
    elif args.tag:
        tag_ver = Version(args.tag.removeprefix("v"))
        (ver,) = versions
        if ver != tag_ver:
            errors.append(f"version {ver} does not match tag {args.tag}")

    print(f"wheels: {[w.name for w in wheels]}")
    print(f"sdist: {[s.name for s in sdists]}")
    print(f"versions: {sorted(map(str, versions))}")
    if errors:
        for e in errors:
            print(f"::error title=check_dist::{e}")
        return 1

    if args.write_sha256sums:
        lines = []
        for p in sorted(wheels + sdists):
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n")
        args.write_sha256sums.write_text("".join(lines), encoding="utf-8")
        print(f"wrote {args.write_sha256sums}:\n{''.join(lines)}")
    print("check_dist: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
