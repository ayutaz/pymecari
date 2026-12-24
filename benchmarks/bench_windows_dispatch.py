"""Low-load CPU/wall repeatability check for the Windows v0.4/RC1 DLLs."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

TEXTS = [
    "東京の23区について調べました。",
    "明日は九時半に駅へ行きます。",
    "音声認識と日本語の読み推定を比較する。",
    "自然言語処理の大規模データを安全に前処理する。",
    "令和六年と二〇二六年の表記を確認します。",
    "三百五十五本の鉛筆を一万円で購入した。",
    "長い文章では、正規化、数値、英数字、記号などを同時に扱います。",
    "OpenAIとGoogle Mecariを同じ条件で測定する。",
]
CORPUS = TEXTS * 32


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


def cpu_seconds() -> tuple[float, float]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    creation, exit_time, kernel, user = (FILETIME() for _ in range(4))
    if not kernel32.GetProcessTimes(
        kernel32.GetCurrentProcess(),
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel),
        ctypes.byref(user),
    ):
        return 0.0, 0.0

    def value(ft: FILETIME) -> float:
        return ((int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)) / 10_000_000

    return value(user), value(kernel)


def pin_one_core() -> bool:
    """Pin only this child process; never changes system affinity."""

    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel32.SetProcessAffinityMask.restype = wintypes.BOOL
    return bool(kernel32.SetProcessAffinityMask(kernel32.GetCurrentProcess(), 1))


def sha256(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode()).hexdigest()


def canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items() if k != "model"}
    if isinstance(value, list):
        return [canonical(v) for v in value]
    return value


def run_child(args: argparse.Namespace) -> dict[str, Any]:
    from pymecari import Analyzer, __version__, _native  # noqa: PLC0415 - load child wheel only

    model = Path(args.model).resolve()
    if args.pin and not pin_one_core():
        raise RuntimeError("SetProcessAffinityMask failed")
    analyzer = Analyzer("prons_pitch", model_path=model, offline=True)
    output = args.output
    list(analyzer.analyze_iter(CORPUS, num_threads=1, batch_size=64, output=output))
    samples: list[dict[str, Any]] = []
    digest = ""
    try:
        for _ in range(args.inner_repeats):
            user0, kernel0 = cpu_seconds()
            wall0 = time.perf_counter()
            values = list(
                analyzer.analyze_iter(CORPUS, num_threads=1, batch_size=64, output=output)
            )
            wall = time.perf_counter() - wall0
            user1, kernel1 = cpu_seconds()
            if output == "pron":
                semantic = values
            else:
                semantic = [canonical(value.to_dict()) for value in values]
            digest = sha256(semantic)
            samples.append(
                {
                    "wall_seconds": wall,
                    "user_seconds": user1 - user0,
                    "kernel_seconds": kernel1 - kernel0,
                    "cpu_seconds": (user1 - user0) + (kernel1 - kernel0),
                }
            )
    finally:
        analyzer.close()
    return {
        "label": args.label,
        "output": output,
        "package_version": __version__,
        "python_runtime": sys.version,
        "machine": platform.machine(),
        "native": _native.build_info(),
        "model_filename": model.name,
        "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "rows": len(CORPUS),
        "unique_rows": len(TEXTS),
        "pin_one_core": bool(args.pin),
        "samples": samples,
        "wall_median": statistics.median(x["wall_seconds"] for x in samples),
        "cpu_median": statistics.median(x["cpu_seconds"] for x in samples),
        "cpu_wall_ratio": statistics.median(x["cpu_seconds"] / x["wall_seconds"] for x in samples),
        "output_sha256": digest,
    }


def invoke(python: str, model: Path, label: str, output: str, inner: int) -> dict[str, Any]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYMECARI_NATIVE_LIB", None)
    env["PYMECARI_OFFLINE"] = "1"
    env["PYMECARI_CACHE_DIR"] = str(model.parents[2])
    env["PYTHONUTF8"] = "1"
    command = [
        python,
        str(Path(__file__).resolve()),
        "--run",
        "--model",
        str(model),
        "--label",
        label,
        "--output",
        output,
        "--inner-repeats",
        str(inner),
        "--pin",
    ]
    completed = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    if completed.returncode:
        raise RuntimeError(f"{label}/{output} failed: {completed.stdout}\n{completed.stderr}")
    for line in reversed(completed.stdout.splitlines()):
        if line.strip().startswith("{"):
            return json.loads(line)
    raise RuntimeError(f"no JSON from {label}: {completed.stdout!r}")


def orchestrate(args: argparse.Namespace) -> None:
    model = Path(args.model).resolve()
    records: list[dict[str, Any]] = []
    for repeat in range(args.repeats):
        order = [("v040", args.v040_python), ("rc1", args.rc_python)]
        if repeat % 2:
            order.reverse()
        for output in ("pron", "result"):
            for label, python in order:
                records.append(invoke(python, model, label, output, args.inner_repeats))
    summaries: dict[str, dict[str, Any]] = {}
    for output in ("pron", "result"):
        summaries[output] = {}
        selected = [x for x in records if x["output"] == output]
        for label in ("v040", "rc1"):
            rows = [x for x in selected if x["label"] == label]
            summaries[output][label] = {
                "n": len(rows),
                "wall_median": statistics.median(x["wall_median"] for x in rows),
                "cpu_median": statistics.median(x["cpu_median"] for x in rows),
                "cpu_wall_ratio_median": statistics.median(x["cpu_wall_ratio"] for x in rows),
                "wall_min": min(x["wall_median"] for x in rows),
                "wall_max": max(x["wall_median"] for x in rows),
                "cpu_min": min(x["cpu_median"] for x in rows),
                "cpu_max": max(x["cpu_median"] for x in rows),
                "output_sha256": sorted({x["output_sha256"] for x in rows}),
            }
        summaries[output]["semantic_output_match"] = (
            summaries[output]["v040"]["output_sha256"] == summaries[output]["rc1"]["output_sha256"]
        )
    result = {
        "schema": 1,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": sys.platform,
        "os": platform.platform(),
        "machine": platform.machine(),
        "corpus_rows": len(CORPUS),
        "corpus_unique_rows": len(TEXTS),
        "repeats": args.repeats,
        "inner_repeats": args.inner_repeats,
        "affinity": "each child pinned to logical CPU mask 0x1",
        "notes": [
            "CPU time is GetProcessTimes user+kernel time; RSS and PSS are not measured here.",
            "The same raw models-20261223 file is passed by model_path to both environments.",
            "Outer order alternates v0.4.0/RC1; no exclusive host reservation.",
        ],
        "summaries": summaries,
        "records": records,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--model", required=True)
    parser.add_argument("--label", default="child")
    parser.add_argument("--output", choices=("pron", "result"), default="pron")
    parser.add_argument("--inner-repeats", type=int, default=4)
    parser.add_argument("--pin", action="store_true")
    parser.add_argument("--v040-python")
    parser.add_argument("--rc-python")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", default="perf.json")
    args = parser.parse_args()
    if args.run:
        print(json.dumps(run_child(args), ensure_ascii=True, separators=(",", ":")))
        return 0
    if not args.v040_python or not args.rc_python:
        parser.error("coordinator requires --v040-python and --rc-python")
    orchestrate(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
