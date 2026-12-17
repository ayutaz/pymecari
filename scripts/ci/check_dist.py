#!/usr/bin/env python3
"""Verify the full set of release artifacts (wheels + sdist) before publishing.

  * one sdist and one wheel per required platform (win_arm64 is optional)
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
}
OPTIONAL_PLATFORMS = {"windows-arm64": r"win_arm64"}
SUPPORTED_PYTHONS = ("3.11", "3.12", "3.13", "3.14", "3.15")


def read_metadata(text: str) -> dict[str, list[str]]:
    msg = Parser().parsestr(text)
    out: dict[str, list[str]] = {}
    for k, v in msg.items():
        out.setdefault(k, []).append(v)
    return out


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
    if len(sdists) != 1:
        errors.append(f"expected one sdist, found {[p.name for p in sdists]}")

    versions: set[Version] = set()
    platforms: dict[str, list[str]] = {}
    for w in wheels:
        _name, ver, _build, tags = parse_wheel_filename(w.name)
        versions.add(ver)
        for t in tags:
            if (t.interpreter, t.abi) != ("py3", "none"):
                errors.append(f"{w.name}: tag {t} is not py3-none-<platform>")
            platforms.setdefault(t.platform, []).append(w.name)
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
            meta = read_metadata(zf.read(meta_name).decode("utf-8"))
            check_metadata(w.name, meta, errors)
            if Version(meta["Version"][0]) != ver:
                errors.append(
                    f"{w.name}: METADATA Version {meta['Version'][0]} != filename version {ver}"
                )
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
                check_metadata(s.name, read_metadata(f.read().decode("utf-8")), errors)
            binaries = [m for m in members if re.search(r"mecari_capi\.(so|dylib|dll)$", m)]
            if binaries:
                errors.append(f"{s.name}: contains prebuilt native libraries {binaries}")

    # Each wheel has one platform tag (no multi-platform wheels are built).
    by_label: dict[str, list[str]] = {}
    for plat, names in platforms.items():
        labels = [
            label
            for label, rx in {**REQUIRED_PLATFORMS, **OPTIONAL_PLATFORMS}.items()
            if re.fullmatch(rx, plat)
        ]
        if not labels:
            errors.append(f"wheels for an unexpected platform {plat}: {names}")
        for label in labels:
            by_label.setdefault(label, []).extend(names)
    for label in REQUIRED_PLATFORMS:
        if label not in by_label:
            errors.append(f"missing wheel for required platform {label}")
    for label, names in by_label.items():
        if len(set(names)) > 1:
            errors.append(f"more than one wheel for {label}: {sorted(set(names))}")
    for label in OPTIONAL_PLATFORMS:
        if label not in by_label:
            print(f"::warning title=check_dist::optional platform {label} has no wheel")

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
