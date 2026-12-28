"""Inspect the six wheels without loading any native code (requires LIEF and packaging)."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

import lief

from scripts.audit_artifacts import inspect_artifact
from scripts.ci.check_dist import REQUIRED_PLATFORMS
from scripts.ci.check_native_deps import LINUX_ALLOWED, MACOS_ALLOWED_PREFIXES, WINDOWS_ALLOWED
from scripts.ci.check_wheel import REPO_ROOT, check, required_license_files


def verify_record(z: zipfile.ZipFile, prefix: str) -> None:
    record = prefix + "RECORD"
    files = [item.filename for item in z.infolist() if not item.is_dir()]
    rows = list(csv.reader(io.StringIO(z.read(record).decode("utf-8"))))
    if sorted(row[0] for row in rows) != sorted(files) or len(files) != len(set(files)):
        raise ValueError("RECORD file list mismatch or duplicates")
    for name, digest, size in rows:
        if name == record:
            if digest or size:
                raise ValueError("RECORD must omit its own hash and size")
            continue
        data = z.read(name)
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
        if digest != "sha256=" + encoded.decode() or size != str(len(data)):
            raise ValueError(f"RECORD mismatch: {name}")


def inspect_wheel(path: Path, platform: str) -> dict:
    report = inspect_artifact(path)
    errors = check(path, REQUIRED_PLATFORMS[platform], True)
    if errors or not report.ok or report.warnings:
        raise ValueError((errors, report.forbidden, report.warnings))
    if (
        report.metadata.get("name") != "pymecari"
        or report.metadata.get("version") != path.name.split("-")[1]
    ):
        raise ValueError("wheel name/version mismatch")
    if report.metadata.get("license-expression") != "Apache-2.0":
        raise ValueError("unexpected license expression")
    with zipfile.ZipFile(path) as z:
        prefix = next(
            n.removesuffix("WHEEL") for n in z.namelist() if n.endswith(".dist-info/WHEEL")
        )
        verify_record(z, prefix)
        licenses = required_license_files()
        for name in licenses:
            content = z.read(prefix + "licenses/" + name)
            if content.replace(b"\r\n", b"\n") != (REPO_ROOT / name).read_bytes().replace(
                b"\r\n", b"\n"
            ):
                raise ValueError(f"license mismatch: {name}")
        (library,) = [
            n for n in z.namelist() if re.search(r"\.(so(?:\.\d+)*|pyd|dll|dylib)$", n, re.I)
        ]
        data = z.read(library)
    binary = lief.parse(data)
    arch = binary.abstract.header.architecture.name
    if arch != ("ARM64" if platform.endswith(("arm64", "aarch64")) else "X86_64"):
        raise ValueError(f"unexpected architecture: {arch}")
    definition = (REPO_ROOT / "native/mecari_capi.def").read_text(encoding="utf-8")
    expected = set(definition.split("EXPORTS", 1)[1].split())
    exports = {f.name for f in binary.exported_functions}
    imports = {getattr(lib, "name", lib) for lib in binary.libraries}
    if platform.startswith("macos"):
        exports = {name.removeprefix("_") for name in exports}
        imports.discard("@rpath/libmecari_capi.dylib")
        allowed = all(lib.startswith(MACOS_ALLOWED_PREFIXES) for lib in imports)
    elif platform.startswith("linux"):
        allowed = all(LINUX_ALLOWED.fullmatch(lib) for lib in imports)
    else:
        allowed = all(WINDOWS_ALLOWED.fullmatch(lib) for lib in imports)
    if not allowed or exports != expected:
        raise ValueError((imports, exports ^ expected))
    return {
        "platform": platform,
        "name": path.name,
        "sha256": report.sha256,
        "metadata": report.metadata,
        "tags": report.tags,
        "record_files": sum(not n.endswith("/") for n in report.files),
        "license_files_matched": len(licenses),
        "native_library": library,
        "native_sha256": hashlib.sha256(data).hexdigest(),
        "architecture": arch,
        "exported_functions_matched": len(exports),
        "dynamic_dependencies": sorted(imports),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.source_sha):
        parser.error("expected full source revision")
    wheels = {}
    for path in sorted(args.directory.glob("*.whl")):
        tags = path.stem.split("-")[-1].split(".")
        (label,) = [
            key
            for key, pattern in REQUIRED_PLATFORMS.items()
            if all(re.fullmatch(pattern, tag) for tag in tags)
        ]
        if label in wheels:
            parser.error(f"duplicate target: {label}")
        wheels[label] = inspect_wheel(path, label)
    if (
        wheels.keys() != REQUIRED_PLATFORMS.keys()
        or len({w["metadata"]["version"] for w in wheels.values()}) != 1
    ):
        parser.error("expected six targets at one version")
    result = {
        "source_sha": args.source_sha,
        "lief": lief.__version__,
        "scope": "Wheel contents, exported functions and dynamic imports only",
        "artifacts": list(wheels.values()),
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
