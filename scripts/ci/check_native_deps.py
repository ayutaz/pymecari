#!/usr/bin/env python3
"""Check that the native library inside a pymecari wheel only depends on system libraries.

  Linux   : ``readelf -d`` NEEDED entries must be in the manylinux system set, minus
            libstdc++.so.6 and libgcc_s.so.1: the wheels link the C++ runtime statically
            (--config=pymecari_static_cxx); ``--allow-dynamic-cxx`` accepts them again
  macOS   : ``otool -L`` dependencies must live in /usr/lib or /System/Library,
            and LC_BUILD_VERSION minos must be <= --macos-min (if given)
  Windows : ``dumpbin /dependents`` (dumpbin located through vswhere) must only list
            OS DLLs, the UCRT (api-ms-win-crt-*, ucrtbase) and VCRUNTIME140(_1).dll,
            which CPython itself ships next to python.exe.

Exported symbols are also listed; anything other than ``mecari_*`` is reported as a
warning (``--strict-exports`` turns it into an error). See docs/ARCHITECTURE.md section 5.

Stdlib only (no pefile / pyelftools) so it runs in any CI image.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

LINUX_ALLOWED = re.compile(
    r"^(libc\.so\.6|libm\.so\.6|libpthread\.so\.0|libdl\.so\.2|librt\.so\.1"
    r"|ld-linux[-\w.]*\.so\.\d)$"
)
# The C++ runtime: in the manylinux policy, but the wheels link it statically.
LINUX_CXX_RUNTIME = re.compile(r"^(libstdc\+\+\.so\.6|libgcc_s\.so\.1)$")
MACOS_ALLOWED_PREFIXES = ("/usr/lib/", "/System/Library/")
WINDOWS_ALLOWED = re.compile(
    r"^(kernel32|kernelbase|ntdll|advapi32|user32|bcrypt|ws2_32|shell32|ole32|oleaut32|dbghelp"
    r"|ucrtbase|vcruntime140|vcruntime140_1|api-ms-win-[\w-]+)\.dll$",
    re.IGNORECASE,
)
# Symbols the platform linker always exports; ignored by the export check.
IGNORED_EXPORTS = re.compile(
    r"^(_init|_fini|__bss_start|_edata|_end|__data_start|data_start|_IO_stdin_used)$"
)


def run(cmd: list[str]) -> str:
    print("+ " + " ".join(cmd), flush=True)
    res = subprocess.run(cmd, check=False, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        raise SystemExit(f"command failed with exit code {res.returncode}: {cmd[0]}")
    return res.stdout


def extract_lib(wheel: Path, dest: Path) -> Path:
    with zipfile.ZipFile(wheel) as zf:
        libs = [
            n
            for n in zf.namelist()
            if n.startswith("pymecari/_lib/") and n.endswith((".so", ".dylib", ".dll"))
        ]
        if len(libs) != 1:
            raise SystemExit(f"expected one native library under pymecari/_lib/, found {libs}")
        zf.extract(libs[0], dest)
        return dest / libs[0]


def find_dumpbin() -> str:
    found = shutil.which("dumpbin")
    if found:
        return found
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    vswhere = Path(pf86) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        raise SystemExit(f"vswhere.exe not found at {vswhere}")
    install = run(
        [
            str(vswhere),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ]
    ).strip()
    if not install:
        # windows-11-arm images may only register the ARM64 component.
        install = run(
            [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"]
        ).strip()
    if not install:
        raise SystemExit("vswhere did not report a Visual Studio installation")
    candidates = sorted(
        glob.glob(
            str(
                Path(install)
                / "VC"
                / "Tools"
                / "MSVC"
                / "*"
                / "bin"
                / "Host*"
                / "*"
                / "dumpbin.exe"
            )
        )
    )
    # Prefer a host binary matching the machine; any dumpbin can read any PE file.
    machine = "arm64" if "ARM" in os.environ.get("PROCESSOR_ARCHITECTURE", "").upper() else "x64"
    preferred = [c for c in candidates if f"Host{machine}".lower() in c.lower()]
    pool = preferred or candidates
    if not pool:
        raise SystemExit(f"dumpbin.exe not found under {install}")
    return pool[-1]


def check_linux(lib: Path, allow_dynamic_cxx: bool) -> tuple[list[str], list[str], list[str]]:
    out = run(["readelf", "-d", "-W", str(lib)])
    deps = re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", out)
    syms_out = run(["nm", "-D", "--defined-only", str(lib)])
    exports = [
        line.split()[-1] for line in syms_out.splitlines() if re.match(r"^\S+\s+[TDBRVWiu]\s", line)
    ]
    print(f"NEEDED: {deps}")
    bad = []
    for d in deps:
        if LINUX_ALLOWED.match(d):
            continue
        if LINUX_CXX_RUNTIME.match(d):
            if allow_dynamic_cxx:
                continue
            d += " (the C++ runtime must be linked statically: --config=pymecari_static_cxx)"
        bad.append(d)
    # A statically linked libstdc++ references no GLIBCXX_/CXXABI_ symbol versions.
    vers = sorted(set(re.findall(r"\b((?:GLIBCXX|CXXABI)_[0-9.]+)", run(["objdump", "-T", str(lib)]))))
    if vers:
        print(f"C++ runtime symbol versions: {vers}")
        if not allow_dynamic_cxx:
            bad.append(f"<references {', '.join(vers)}: the C++ runtime is not linked statically>")
    return bad, exports, deps


def check_macos(lib: Path, macos_min: str | None) -> tuple[list[str], list[str], list[str]]:
    out = run(["otool", "-L", str(lib)])
    lines = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
    deps = [ln.split(" (")[0] for ln in lines]
    # The first entry of `otool -L` on a dylib is its own install name (LC_ID_DYLIB).
    id_out = run(["otool", "-D", str(lib)]).splitlines()
    own_id = id_out[1].strip() if len(id_out) > 1 else None
    deps = [d for d in deps if d != own_id]
    print(f"install name: {own_id}\ndependencies: {deps}")
    bad = [d for d in deps if not d.startswith(MACOS_ALLOWED_PREFIXES)]
    if macos_min:
        load = run(["otool", "-l", str(lib)])
        minos = re.findall(r"cmd LC_BUILD_VERSION.*?minos (\S+)", load, re.S) or re.findall(
            r"cmd LC_VERSION_MIN_MACOSX.*?version (\S+)", load, re.S
        )
        print(f"minos: {minos}")

        def ver(v: str) -> tuple[int, ...]:
            return tuple(int(x) for x in v.split("."))

        for v in minos:
            if ver(v) > ver(macos_min):
                bad.append(f"<minos {v} is newer than the deployment target {macos_min}>")
    syms_out = run(["nm", "-gU", str(lib)])
    exports = [line.split()[-1].removeprefix("_") for line in syms_out.splitlines() if line.strip()]
    return bad, exports, deps


def check_windows(lib: Path) -> tuple[list[str], list[str], list[str]]:
    dumpbin = find_dumpbin()
    out = run([dumpbin, "/nologo", "/dependents", str(lib)])
    m = re.search(r"Image has the following dependencies:\s*\n(.*?)\n\s*\n", out, re.S)
    deps = [ln.strip() for ln in m.group(1).splitlines() if ln.strip()] if m else []
    if not m:
        print(out)
        raise SystemExit("could not parse `dumpbin /dependents` output")
    delay = re.search(
        r"Image has the following delay load dependencies:\s*\n(.*?)\n\s*\n", out, re.S
    )
    if delay:
        deps += [ln.strip() for ln in delay.group(1).splitlines() if ln.strip()]
    print(f"dependencies: {deps}")
    bad = [d for d in deps if not WINDOWS_ALLOWED.match(d)]
    exp_out = run([dumpbin, "/nologo", "/exports", str(lib)])
    exports = re.findall(r"^\s+\d+\s+[0-9A-F]+\s+[0-9A-F]+\s+(\S+)", exp_out, re.M)
    return bad, exports, deps


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("wheel", type=Path, help="wheel file or directory with exactly one wheel")
    ap.add_argument("--macos-min", help="maximum allowed LC_BUILD_VERSION minos, e.g. 11.0")
    ap.add_argument(
        "--strict-exports",
        action="store_true",
        help="fail if symbols other than mecari_* are exported",
    )
    ap.add_argument(
        "--allow-dynamic-cxx",
        action="store_true",
        help="Linux: accept libstdc++.so.6 / libgcc_s.so.1 (a build without pymecari_static_cxx)",
    )
    ap.add_argument("--native-report", type=Path, help="bind direct imports to an audited binary")
    args = ap.parse_args()

    wheel = args.wheel
    if wheel.is_dir():
        wheels = sorted(wheel.glob("*.whl"))
        if len(wheels) != 1:
            raise SystemExit(f"expected exactly one wheel in {wheel}, found {wheels}")
        wheel = wheels[0]

    with tempfile.TemporaryDirectory() as tmp:
        lib = extract_lib(wheel, Path(tmp))
        print(f"checking {lib.name} from {wheel.name}")
        library_hash = hashlib.sha256(lib.read_bytes()).hexdigest()
        if sys.platform.startswith("linux"):
            bad, exports, deps = check_linux(lib, args.allow_dynamic_cxx)
        elif sys.platform == "darwin":
            bad, exports, deps = check_macos(lib, args.macos_min)
        elif sys.platform == "win32":
            bad, exports, deps = check_windows(lib)
        else:
            raise SystemExit(f"unsupported platform {sys.platform}")

    exports = [e for e in exports if not IGNORED_EXPORTS.match(e)]
    foreign = sorted(e for e in exports if not e.startswith("mecari_"))
    print(f"exported symbols: {len(exports)} total, {len(exports) - len(foreign)} mecari_*")
    rc = 0
    if not any(e.startswith("mecari_") for e in exports):
        print("::error title=check_native_deps::no mecari_* symbol is exported")
        rc = 1
    if foreign:
        level = "error" if args.strict_exports else "warning"
        shown = ", ".join(foreign[:20]) + (" ..." if len(foreign) > 20 else "")
        print(
            f"::{level} title=check_native_deps::"
            f"{len(foreign)} non-mecari_* symbols exported: {shown}"
        )
        if args.strict_exports:
            rc = 1
    if bad:
        for b in bad:
            print(f"::error title=check_native_deps::non-system dependency: {b}")
        rc = 1
    if rc == 0:
        if args.native_report:
            report = json.loads(args.native_report.read_bytes())
            if report["build_library_sha256"] != library_hash:
                raise ValueError("dependency scan and audited native library differ")
            if not deps:
                raise ValueError("no system imports detected")
            report["dynamic_imports"] = sorted(set(deps))
            args.native_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        print("check_native_deps: OK")
    return rc


if __name__ == "__main__":
    sys.exit(main())
