#!/usr/bin/env python3
"""Validate a built pymecari wheel (tags, purelib flag, bundled native library).

Checks (all must pass, otherwise exit 1):
  * exactly one wheel in the given directory (or the given file)
  * filename tag is ``py3-none-<platform>`` and the platform is not ``any``
  * the platform tag matches ``--expect-platform`` (a full-match regex)
  * the WHEEL file lists the same tag and ``Root-Is-Purelib: false``
  * the wheel contains ``pymecari/_lib/<native library>`` for that platform
  * the wheel contains ``pymecari/__init__.py`` and ``pymecari/py.typed``
  * ``*.dist-info/licenses/`` holds ``LICENSE``, ``THIRD_PARTY_NOTICES.md`` and every file of
    the repository's ``licenses/`` directory (license texts of the statically linked code)
  * with ``--forbid-vendored-libs``: no ``pymecari.libs/`` / ``.dylibs/`` directory
    (i.e. auditwheel/delocate did not graft any external shared library; the design
    links libc++/ICU/abseil statically, see docs/ARCHITECTURE.md section 5)

Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from email.parser import Parser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def required_license_files() -> list[str]:
    """Paths under ``*.dist-info/licenses/`` that every wheel must contain."""
    texts = sorted(p.name for p in (REPO_ROOT / "licenses").iterdir() if p.is_file())
    return ["LICENSE", "THIRD_PARTY_NOTICES.md", *(f"licenses/{n}" for n in texts)]


WHEEL_NAME_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.]+)-(?P<version>[^-]+)(-(?P<build>\d[^-]*))?"
    r"-(?P<py>[^-]+)-(?P<abi>[^-]+)-(?P<plat>[^-]+)\.whl$"
)


def native_lib_name(plat: str) -> str:
    if plat.startswith(("manylinux", "musllinux", "linux")):
        return "libmecari_capi.so"
    if plat.startswith("macosx"):
        return "libmecari_capi.dylib"
    if plat.startswith("win"):
        return "mecari_capi.dll"
    raise ValueError(f"unknown platform tag {plat!r}")


def find_wheel(path: Path) -> Path:
    if path.is_file():
        return path
    wheels = sorted(path.glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected exactly one wheel in {path}, found {[w.name for w in wheels]}")
    return wheels[0]


def check(wheel: Path, expect_platform: str | None, forbid_vendored: bool) -> list[str]:
    errors: list[str] = []
    m = WHEEL_NAME_RE.match(wheel.name)
    if not m:
        return [f"cannot parse wheel filename {wheel.name!r}"]
    name, py, abi, plat = m["name"], m["py"], m["abi"], m["plat"]
    print(f"wheel: {wheel.name}\n  name={name} python={py} abi={abi} platform={plat}")
    if name.lower() != "pymecari":
        errors.append(f"distribution name is {name!r}, expected 'pymecari'")
    if py != "py3":
        errors.append(
            f"python tag is {py!r}, expected 'py3' (C ABI + ctypes, one wheel per platform)"
        )
    if abi != "none":
        errors.append(f"abi tag is {abi!r}, expected 'none'")
    if plat == "any":
        errors.append("platform tag is 'any': the wheel was built as pure Python")
    for p in plat.split("."):
        if "universal2" in p:
            errors.append(f"platform tag {p!r} is universal2 but the native library is single-arch")
    if expect_platform:
        # auditwheel may emit a compressed tag set such as
        # "manylinux_2_27_x86_64.manylinux_2_28_x86_64" when the library is
        # compatible with an even older glibc. Require the expected tag to be
        # present and every sub-tag to target the same architecture.
        subtags = plat.split(".")
        matched = [p for p in subtags if re.fullmatch(expect_platform, p)]
        if not matched:
            errors.append(f"platform tag {plat!r} does not match expected /{expect_platform}/")
        else:
            arch = re.sub(r"^(manylinux|musllinux)_\d+_\d+_|^macosx_\d+_\d+_|^win_", "", matched[0])
            for p in subtags:
                if not p.endswith(arch):
                    errors.append(f"platform sub-tag {p!r} targets a different arch than {arch!r}")

    with zipfile.ZipFile(wheel) as zf:
        names = zf.namelist()
        dist_info = [n for n in names if re.match(r"^[^/]+\.dist-info/WHEEL$", n)]
        if len(dist_info) != 1:
            errors.append(f"expected one *.dist-info/WHEEL, found {dist_info}")
        else:
            meta = Parser().parsestr(zf.read(dist_info[0]).decode("utf-8"))
            purelib = (meta.get("Root-Is-Purelib") or "").strip().lower()
            if purelib != "false":
                errors.append(f"Root-Is-Purelib is {purelib!r}, expected 'false'")
            tags = [t.strip() for t in meta.get_all("Tag") or []]
            expected_tags = {f"{py}-{abi}-{p}" for p in plat.split(".")}
            if set(tags) != expected_tags:
                errors.append(
                    f"WHEEL Tag entries {tags} do not match filename tags {sorted(expected_tags)}"
                )
            print(f"  WHEEL: Root-Is-Purelib={purelib} Tag={tags}")

        try:
            lib = native_lib_name(plat)
        except ValueError as e:
            errors.append(str(e))
        else:
            lib_entry = f"pymecari/_lib/{lib}"
            if lib_entry not in names:
                errors.append(f"{lib_entry} is missing from the wheel")
            else:
                size = zf.getinfo(lib_entry).file_size
                print(f"  native library: {lib_entry} ({size / 1e6:.1f} MB)")
                if size < 100_000:
                    errors.append(f"{lib_entry} is suspiciously small ({size} bytes)")
        for required in ("pymecari/__init__.py", "pymecari/py.typed"):
            if required not in names:
                errors.append(f"{required} is missing from the wheel")
        lic_dirs = {n.split("/")[0] for n in names if re.match(r"^[^/]+\.dist-info/licenses/", n)}
        lic_prefix = f"{sorted(lic_dirs)[0]}/licenses/" if len(lic_dirs) == 1 else ""
        missing = [f for f in required_license_files() if lic_prefix + f not in names]
        if not lic_prefix:
            errors.append("the wheel has no *.dist-info/licenses/ directory")
        elif missing:
            errors.append(f"license files missing from {lic_prefix}: {missing}")
        else:
            print(f"  license files: {len(required_license_files())} in {lic_prefix}")
        vendored = sorted(
            {n.split("/")[0] for n in names if n.split("/")[0].endswith((".libs", ".dylibs"))}
        )
        vendored += sorted({n for n in names if "/.dylibs/" in n})
        if vendored:
            msg = f"external shared libraries were grafted into the wheel: {vendored}"
            if forbid_vendored:
                errors.append(msg)
            else:
                print(f"  warning: {msg}")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "wheel", type=Path, help="wheel file or a directory containing exactly one wheel"
    )
    ap.add_argument(
        "--expect-platform",
        help="regex the platform tag must fully match, e.g. 'manylinux_2_28_x86_64'",
    )
    ap.add_argument("--forbid-vendored-libs", action="store_true")
    args = ap.parse_args()
    wheel = find_wheel(args.wheel)
    errors = check(wheel, args.expect_platform, args.forbid_vendored_libs)
    if errors:
        for e in errors:
            print(f"::error title=check_wheel::{e}")
        return 1
    print("check_wheel: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
