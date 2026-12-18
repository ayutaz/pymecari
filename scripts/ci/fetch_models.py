#!/usr/bin/env python3
"""Download the official Mecari models into the pymecari cache layout and verify SHA256.

CI-only helper. It does not import pymecari, so it can prepare models for the
official CLI (compatibility workflow) and for jobs that test an installed wheel.

Layout (same as pymecari.models): <cache-dir>/models/<release>/<filename>

Usage:
    python scripts/ci/fetch_models.py --cache-dir .model-cache readings prons prons_pitch
    python scripts/ci/fetch_models.py --cache-dir .model-cache --print-path prons_pitch
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
import urllib.request
from pathlib import Path

RELEASE = "models-20261217"
BASE_URL = f"https://github.com/google/mecari/releases/download/{RELEASE}"

# name -> (filename, sha256, size). Digests taken from the GitHub release asset
# metadata of google/mecari@models-20261217 (also listed in its SHA256SUMS.txt).
MODELS: dict[str, tuple[str, str, int]] = {
    "readings": (
        "mecari_readings.bin.xz",
        "dfcf53d2e345eb813029be6d40d7f3a33e601a9bd61bc8c1135af101dc566eec",
        14992520,
    ),
    "readings_pitch": (
        "mecari_readings_pitch.bin.xz",
        "6432854b18cd850b2f3108121c892c431891884235fb7aadbbc3155e015d7234",
        26280884,
    ),
    "prons": (
        "mecari_prons.bin.xz",
        "4e5ae5d24769d640bc2086c637b4eb0ccbf71c240a82fa94c18567a8a5f751a9",
        15178696,
    ),
    "prons_pitch": (
        "mecari_prons_pitch.bin.xz",
        "661a8400f6e15a846ba435a8cb00023c32d87fa724ef3b0850cb06c93bcef3d8",
        25312888,
    ),
    "tenji": (
        "mecari_tenji.bin.xz",
        "a592d7afd1431ddfdcb57583411e7be2819b9b7dd8c9b285f820608d74cbb1f5",
        12717308,
    ),
    # Auxiliary model (pymecari.PronAligner); raw FlatBuffer, not XZ.
    "pron_aligner": (
        "mecari_pron_aligner.bin",
        "f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918",
        556696,
    ),
}
DEFAULT_SET = ("readings", "readings_pitch", "prons", "prons_pitch", "pron_aligner")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_path(cache_dir: Path, name: str) -> Path:
    return cache_dir / "models" / RELEASE / MODELS[name][0]


def fetch(cache_dir: Path, name: str, retries: int = 4) -> Path:
    filename, sha256, size = MODELS[name]
    dest = model_path(cache_dir, name)
    if dest.is_file():
        actual = sha256_of(dest)
        if actual == sha256:
            print(f"[fetch_models] {name}: cached and verified ({dest})")
            return dest
        print(f"[fetch_models] {name}: cached file has wrong sha256 {actual}; re-downloading")
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = f"{BASE_URL}/{filename}"
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pymecari-ci"})
            with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            got_size = tmp.stat().st_size
            if got_size != size:
                raise RuntimeError(f"size mismatch: expected {size}, got {got_size}")
            actual = sha256_of(tmp)
            if actual != sha256:
                raise RuntimeError(f"sha256 mismatch: expected {sha256}, got {actual}")
            os.replace(tmp, dest)
            print(f"[fetch_models] {name}: downloaded and verified ({dest})")
            return dest
        except Exception as e:  # retry on any network / IO error
            last_err = e
            tmp.unlink(missing_ok=True)
            print(
                f"[fetch_models] {name}: attempt {attempt}/{retries} failed: {e}", file=sys.stderr
            )
            time.sleep(min(30, 2**attempt))
    raise SystemExit(f"[fetch_models] {name}: giving up: {last_err}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--cache-dir", required=True, type=Path)
    ap.add_argument(
        "--print-path", metavar="NAME", help="print the cached path of NAME and exit (no download)"
    )
    ap.add_argument("models", nargs="*", help=f"model names (default: {' '.join(DEFAULT_SET)})")
    args = ap.parse_args()
    cache_dir = args.cache_dir.resolve()
    if args.print_path:
        if args.print_path not in MODELS:
            ap.error(f"unknown model {args.print_path!r}")
        print(model_path(cache_dir, args.print_path))
        return 0
    names = args.models or list(DEFAULT_SET)
    unknown = [n for n in names if n not in MODELS]
    if unknown:
        ap.error(f"unknown model(s): {unknown}; choose from {sorted(MODELS)}")
    for n in names:
        fetch(cache_dir, n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
