#!/usr/bin/env python3
"""Build and run the bounded native C-ABI fuzz target.

The target is deliberately opt-in: it needs a clang toolchain and a native
workspace with sanitizer support. A missing target is an error rather than a
successful (skipped) security result.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import build_native
except ModuleNotFoundError:  # pragma: no cover - direct module loading in tests
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_native

ROOT = Path(__file__).resolve().parents[1]
TARGET = "//pymecari_native/fuzz:mecari_capi_fuzz"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bazel", default=os.environ.get("BAZEL", "bazelisk"))
    parser.add_argument(
        "--corpus",
        type=Path,
        help="optional seed corpus; omit to let libFuzzer start without files",
    )
    parser.add_argument(
        "--ws-dir",
        type=Path,
        default=ROOT / "build" / "ws-fuzz",
        help="dedicated Bazel workspace (recreated before the build)",
    )
    parser.add_argument(
        "--model",
        type=Path,
        help="optional fixed verified model for text-pipeline fuzzing",
    )
    parser.add_argument(
        "--model-sha256",
        help="expected SHA-256 for --model (recommended for downloaded assets)",
    )
    parser.add_argument("--max-total-time", type=int, default=60)
    parser.add_argument("--runs", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)

    corpus = args.corpus.resolve() if args.corpus is not None else None
    if corpus is not None and not corpus.is_dir():
        parser.error(f"corpus directory does not exist: {corpus}")
    model = args.model.resolve() if args.model is not None else None
    if args.model_sha256 is not None and model is None:
        parser.error("--model-sha256 requires --model")
    if model is not None:
        if not model.is_file():
            parser.error(f"model file does not exist: {model}")
        if model.stat().st_size > 64 << 20:
            parser.error("model file exceeds the 64 MiB fuzzing limit")
        if args.model_sha256 is not None:
            digest = hashlib.sha256(model.read_bytes()).hexdigest()
            if digest.lower() != args.model_sha256.lower():
                parser.error("--model SHA-256 does not match")
    ws = args.ws_dir.resolve()
    build_native.prepare_workspace(ws)
    bazel = shutil.which(args.bazel) or args.bazel
    sanitizer_flags = [
        "--copt=-fsanitize=address,undefined,fuzzer-no-link",
        "--linkopt=-fsanitize=address,undefined",
        # Bazel invokes clang (rather than clang++) for C++ link actions in
        # this workspace.  Select the C++ driver mode explicitly so Clang
        # adds the C++ compiler-rt UBSan runtime as well as ASan.  Without
        # this, vptr/type-cache instrumentation from ICU and Subako can leave
        # __ubsan_* symbols unresolved at the final link step.
        "--linkopt=--driver-mode=g++",
    ]
    common = build_native.bazel_common_args(
        argparse.Namespace(config="opt", extra_config=[], bazel_arg=[], macos_min=None),
        ws,
    )
    build = [
        bazel,
        "build",
        f"--jobs={max(1, args.jobs)}",
        *common,
        *sanitizer_flags,
        TARGET,
    ]
    subprocess.run(build, cwd=ws, check=True)
    fuzz_args = [f"-max_total_time={max(1, args.max_total_time)}"]
    if corpus is not None:
        fuzz_args.insert(0, str(corpus))
    if args.runs > 0:
        fuzz_args.append(f"-runs={args.runs}")
    runtime_env = os.environ.copy()
    runtime_env.pop("PYMECARI_FUZZ_MODEL", None)
    if model is not None:
        runtime_env["PYMECARI_FUZZ_MODEL"] = str(model)
    result = subprocess.run(
        [
            bazel,
            "run",
            f"--jobs={max(1, args.jobs)}",
            *common,
            *sanitizer_flags,
            TARGET,
            "--",
            *fuzz_args,
        ],
        cwd=ws,
        env=runtime_env,
        check=False,
    )
    if result.returncode != 0:
        print("native fuzz target failed", file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
