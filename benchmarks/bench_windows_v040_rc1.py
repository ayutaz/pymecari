"""Controlled Windows x64 v0.4.0 vs 0.5.0rc1 benchmark.

This file intentionally lives under ``.cache``.  It is an evidence script for
the release audit, not part of the pymecari package.  The coordinator invokes
each installed environment in an interleaved A/B order so process startup and
short-lived host load are not all assigned to one version.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
from typing import Any
from ctypes import wintypes


TEXTS = [
    "東京の23区について調べました。",
    "明日は九時半に駅へ行きます。",
    "音声認識と日本語の読み推定を比較する。",
    "自然言語処理の大規模データを安全に前処理する。",
    "令和六年と二〇二六年の表記を確認します。",
    "三百五十五本の鉛筆を一万円で購入した。",
    "これは短い文です。",
    "長い文章では、正規化、数値、英数字、記号などを同時に扱います。",
    "OpenAIとGoogle Mecariを同じ条件で測定する。",
    "ひらがな、カタカナ、漢字、ABC123を含む入力です。",
    "括弧（注記）や句読点、長音ー、促音っも含めます。",
    "東京都千代田区丸の内一丁目一番地。",
    "データセットの行番号と入力順序を維持します。",
    "エラーが発生しても再開できることを確認する。",
    "二〇二六年十二月二十五日、気温は三度でした。",
    "ユーザー辞書を使わない標準推論のベンチマークです。",
]
# Keep the workload large enough to amortize timing noise while retaining a
# bounded, fully reproducible input.  Repetition is intentional and reported.
CORPUS = TEXTS * 8


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def memory_counters() -> tuple[int, int]:
    """Return current and peak working set in bytes (Windows, no dependency)."""

    if os.name != "nt":
        return 0, 0
    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    get_info = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    get_info.restype = wintypes.BOOL
    ok = get_info(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    if not ok:
        return 0, 0
    return int(counters.WorkingSetSize), int(counters.PeakWorkingSetSize)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical(value: Any) -> Any:
    """Remove version/path metadata before comparing semantic outputs."""

    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items() if k != "model"}
    if isinstance(value, list):
        return [canonical(v) for v in value]
    return value


def run_child(args: argparse.Namespace) -> dict[str, Any]:
    from pymecari import Analyzer, __version__
    from pymecari import _native

    model = Path(args.model).resolve()
    model_sha = file_sha256(model)
    native_info = _native.build_info()
    start_current, start_peak = memory_counters()
    analyzer = None
    cold_started = time.perf_counter() if args.case == "cold" else None
    try:
        analyzer = Analyzer("prons_pitch", model_path=model, offline=True)
        if args.case == "cold":
            result = analyzer.analyze(CORPUS[0])
            assert cold_started is not None
            elapsed = time.perf_counter() - cold_started
            payload = result.to_dict()
            current, peak = memory_counters()
            return {
                "kind": "cold",
                "label": args.label,
                "package_version": __version__,
                "python_runtime": sys.version,
                "machine": platform.machine(),
                "native": native_info,
                "model_filename": model.name,
                "model_sha256": model_sha,
                "rows": 1,
                "seconds": elapsed,
                "rss_current_bytes": current,
                "rss_peak_bytes": peak,
                "rss_delta_from_start_bytes": max(0, peak - start_peak),
                "output_sha256": hashlib.sha256(
                    json.dumps(canonical(payload), ensure_ascii=True, sort_keys=True).encode()
                ).hexdigest(),
            }

        output = "pron" if "_pron_" in args.case else "result"
        threads = int(args.case.rsplit("_", 1)[-1])
        # Warm-up is excluded from measurements and keeps model pages hot.
        list(analyzer.analyze_iter(CORPUS, num_threads=threads, batch_size=32, output=output))
        samples: list[float] = []
        peak = start_peak
        output_digest = ""
        for _ in range(args.inner_repeats):
            t0 = time.perf_counter()
            values = list(
                analyzer.analyze_iter(CORPUS, num_threads=threads, batch_size=32, output=output)
            )
            samples.append(time.perf_counter() - t0)
            _, observed_peak = memory_counters()
            peak = max(peak, observed_peak)
            if output == "pron":
                semantic = values
            else:
                semantic = [canonical(value.to_dict()) for value in values]
            encoded = json.dumps(semantic, ensure_ascii=True, sort_keys=True).encode()
            output_digest = hashlib.sha256(encoded).hexdigest()
        current, observed_peak = memory_counters()
        peak = max(peak, observed_peak)
        return {
            "kind": "warm",
            "label": args.label,
            "case": args.case,
            "output": output,
            "threads": threads,
            "package_version": __version__,
            "python_runtime": sys.version,
            "machine": platform.machine(),
            "native": native_info,
            "model_filename": model.name,
            "model_sha256": model_sha,
            "rows": len(CORPUS),
            "inner_repeats": args.inner_repeats,
            "seconds": samples,
            "seconds_median": statistics.median(samples),
            "rows_per_second_median": len(CORPUS) / statistics.median(samples),
            "rss_current_bytes": current,
            "rss_peak_bytes": peak,
            "rss_delta_from_start_bytes": max(0, peak - start_peak),
            "output_sha256": output_digest,
        }
    finally:
        if analyzer is not None:
            analyzer.close()


def invoke(
    python: str, script: Path, model: Path, label: str, case: str, inner_repeats: int
) -> dict[str, Any]:
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYMECARI_NATIVE_LIB"):
        env.pop(name, None)
    env["PYMECARI_OFFLINE"] = "1"
    env["PYMECARI_CACHE_DIR"] = str(model.parents[2])
    env["PYTHONUTF8"] = "1"
    command = [
        python,
        str(script),
        "--run",
        "--model",
        str(model),
        "--label",
        label,
        "--case",
        case,
        "--inner-repeats",
        str(inner_repeats),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    if completed.returncode:
        raise RuntimeError(
            f"{label}/{case} failed ({completed.returncode})\n"
            f"stdout={completed.stdout}\nstderr={completed.stderr}"
        )
    for line in reversed(completed.stdout.splitlines()):
        if line.strip().startswith("{"):
            return json.loads(line)
    raise RuntimeError(f"{label}/{case} did not return JSON: {completed.stdout!r}")


def orchestrate(args: argparse.Namespace) -> dict[str, Any]:
    script = Path(__file__).resolve()
    model = Path(args.model).resolve()
    cases = [
        "cold",
        "warm_pron_1",
        "warm_full_1",
        "warm_pron_4",
        "warm_full_4",
        "warm_pron_8",
        "warm_full_8",
    ]
    records: list[dict[str, Any]] = []
    for repeat in range(args.repeats):
        for case in cases:
            order = [("v040", args.v040_python), ("rc1", args.rc_python)]
            if repeat % 2:
                order.reverse()
            for label, python in order:
                records.append(
                    invoke(
                        python,
                        script,
                        model,
                        label,
                        case,
                        1 if case == "cold" else args.inner_repeats,
                    )
                )
    by_case: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for record in records:
        case = str(record.get("case", "cold"))
        by_case.setdefault(case, {}).setdefault(str(record["label"]), []).append(record)
    comparisons: dict[str, Any] = {}
    for case, labels in by_case.items():
        row: dict[str, Any] = {}
        for label, values in labels.items():
            samples = [float(v["seconds_median"] if case != "cold" else v["seconds"]) for v in values]
            row[label] = {
                "n": len(samples),
                "seconds_median": statistics.median(samples),
                "seconds_min": min(samples),
                "seconds_max": max(samples),
                "rows_per_second_median": (
                    statistics.median([float(v["rows_per_second_median"]) for v in values])
                    if case != "cold"
                    else None
                ),
                "rss_delta_median_bytes": statistics.median(
                    [int(v["rss_delta_from_start_bytes"]) for v in values]
                ),
                "output_sha256": sorted({v["output_sha256"] for v in values}),
            }
        row["semantic_output_match"] = bool(
            len({h for value in row.values() if isinstance(value, dict) for h in value["output_sha256"]})
            <= 1
        )
        comparisons[case] = row
    result = {
        "schema": 1,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": sys.platform,
        "os": platform.platform(),
        "machine": platform.machine(),
        "python_coordinator": sys.version,
        "model_filename": model.name,
        "model_sha256": file_sha256(model),
        "corpus_rows": len(CORPUS),
        "corpus_unique_rows": len(TEXTS),
        "repeats": args.repeats,
        "inner_repeats": args.inner_repeats,
        "cold_definition": "fresh process; Analyzer construction and one analysis included",
        "warm_definition": "Analyzer constructed once; one warm-up excluded; analyze_iter only measured",
        "notes": [
            "Windows current/peak working set is measured with GetProcessMemoryInfo; it is not PSS/USS.",
            "The corpus intentionally repeats 16 fixed Japanese sentences eight times.",
            "Interleaving alternates v0.4.0/RC1 order on each outer repeat; no exclusive host reservation.",
            "Selected-field construction is Analyzer.analyze_iter(output='pron'); full is output='result'.",
        ],
        "comparisons": comparisons,
        "records": records,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--orchestrate", action="store_true")
    parser.add_argument("--model", required=True)
    parser.add_argument("--label", default="child")
    parser.add_argument("--case", default="cold")
    parser.add_argument("--inner-repeats", type=int, default=4)
    parser.add_argument("--v040-python")
    parser.add_argument("--rc-python")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out", default="benchmark.json")
    args = parser.parse_args()
    if args.run:
        print(json.dumps(run_child(args), ensure_ascii=True, separators=(",", ":")))
        return 0
    if not args.orchestrate or not args.v040_python or not args.rc_python:
        parser.error("use --run or --orchestrate with --v040-python and --rc-python")
    orchestrate(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
