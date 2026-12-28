#!/usr/bin/env python3
"""Download the official Mecari models into the pymecari cache layout and verify SHA256.

CI-only helper. It imports only the source model manifest (not the native
library or any network-backed API), so it can prepare models before installing
the wheel for the official CLI compatibility workflow.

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

# Keep this helper runnable directly from a source checkout.  Importing the
# model manifest has no network side effect and avoids maintaining a second set
# of release filenames and digests in CI code.  ``pymecari`` itself is not
# installed in the wheel-building jobs yet, so add only the source directory.
_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from pymecari import models as _model_manifest  # noqa: E402

AUX_MODELS = _model_manifest.AUX_MODELS
ANALYSIS_MODELS = _model_manifest.MODELS
ModelSpec = _model_manifest.ModelSpec
resolve_model = _model_manifest.resolve_model


# Compatibility aliases for callers that imported these constants from this
# CI helper before the manifest was consolidated into pymecari.models.
RELEASE = next(iter(ANALYSIS_MODELS.values())).release
MODELS: dict[str, ModelSpec] = {**ANALYSIS_MODELS, **AUX_MODELS}
DEFAULT_SET = tuple(MODELS)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_path(cache_dir: Path, name: str) -> Path:
    spec = resolve_model(name)
    root = cache_dir / "models"
    if spec.cache_namespace:
        root /= spec.cache_namespace
    return root / spec.release / spec.filename


def fetch(cache_dir: Path, name: str, retries: int = 4) -> Path:
    spec = MODELS[name]
    sha256, size = spec.sha256, spec.size
    dest = model_path(cache_dir, name)
    if dest.is_file():
        actual = sha256_of(dest)
        if actual == sha256:
            print(f"[fetch_models] {name}: cached and verified ({dest})")
            return dest
        print(f"[fetch_models] {name}: cached file has wrong sha256 {actual}; re-downloading")
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = spec.url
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
