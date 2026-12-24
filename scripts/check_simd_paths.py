"""Check Gloop/Subako SIMD guards and optionally inspect a native binary.

This is an evidence check, not a benchmark and not an optimizer.  It is kept
outside the package so it cannot affect normal builds or imports.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path


def require(path: Path, pattern: str, label: str) -> None:
    text = path.read_text(encoding="utf-8")
    if re.search(pattern, text, re.MULTILINE) is None:
        raise SystemExit(f"missing {label}: {path}")


def inspect_sources(gloop: Path, subako: Path) -> None:
    nthbit_h = gloop / "gloop/util/coding/elias_fano/nthbit.h"
    nthbit_cc = gloop / "gloop/util/coding/elias_fano/nthbit.cc"
    coding_h = gloop / "gloop/util/coding/elias_fano/coding.h"
    indexer_cc = subako / "subako_nlp/structured_perceptron/feature_indexer.cc"
    for path in (nthbit_h, nthbit_cc, coding_h, indexer_cc):
        if not path.is_file():
            raise SystemExit(f"missing source: {path}")

    require(nthbit_h, r"defined\(__x86_64__\).*defined\(__BMI2__\)", "x86 PDEP guard")
    require(
        nthbit_h,
        r"defined\(__aarch64__\)[\s\S]*?defined\(__linux__\)[\s\S]*?defined\(__ARM_NEON\)",
        "AArch64 BDEP guard",
    )
    require(nthbit_cc, r"SupportsBmi2\(\)", "runtime BMI2 detection")
    require(nthbit_cc, r"kAmdNaples", "Naples fallback")
    require(nthbit_cc, r"kAmdRome", "Rome fallback")
    require(nthbit_cc, r"HWCAP2_SVEBITPERM", "AArch64 runtime capability check")
    require(coding_h, r"size_t Find\(uint64_t v\) const", "Elias-Fano Find")
    require(indexer_cc, r"lookup_cache\(\)", "static lookup cache")
    require(indexer_cc, r"LookupDecoder\(fp\)", "uncached fallback")

    print("source guards: PASS")
    print("  x86-64 PDEP: compile-time BMI2 guard + runtime CPU guard")
    print("  AArch64 BDEP: Linux/NEON guard + runtime HWCAP guard")
    print("  FeatureIndexer: static cache with Elias-Fano fallback")


def inspect_binary(binary: Path) -> None:
    if not binary.is_file():
        raise SystemExit(f"binary not found: {binary}")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    tool = shutil.which("llvm-objdump") or shutil.which("objdump")
    print(f"binary: {binary}")
    print(f"sha256: {digest}")
    if tool is None:
        print("assembly: UNVERIFIED (llvm-objdump/objdump unavailable)")
        return
    commands = [tool, "-d", str(binary)]
    result = subprocess.run(commands, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        print(f"assembly: UNVERIFIED ({tool} failed: {result.returncode})")
        return
    lines = [
        line
        for line in result.stdout.splitlines()
        if re.search(r"\bpdep\b|\bbdep\b", line, re.I)
    ]
    print(f"assembly deposit instructions: {len(lines)}")
    for line in lines[:20]:
        print(f"  {line.strip()}")
    if lines:
        print("assembly: OBSERVED (instruction presence only; no runtime claim)")
    else:
        print("assembly: OBSERVED (no pdep/bdep; no runtime claim)")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gloop-root", type=Path, required=True)
    parser.add_argument("--subako-root", type=Path, required=True)
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    inspect_sources(args.gloop_root, args.subako_root)
    if args.binary is None:
        print("assembly: UNVERIFIED (no binary supplied)")
    else:
        inspect_binary(args.binary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
