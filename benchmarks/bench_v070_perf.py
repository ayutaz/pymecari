"""Small, repeatable v0.6/v0.7 performance probe.

This probe deliberately keeps the input and API set small enough for pull
requests.  It separates a fresh-process cold call from warm batch calls and
records the Python and model metadata beside every sample.  It is a reference
measurement, not a performance gate.

Example::

    PYTHONPATH=src python benchmarks/bench_v070_perf.py \
      --input benchmarks/data/hard_readings.tsv --model prons_pitch \
      --threads 1,2,4,8 --repeat 3 --out result.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _texts(path: Path, limit: int | None) -> list[str]:
    if path.suffix.lower() == ".tsv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(
                (line for line in stream if not line.startswith("#")), delimiter="\t"
            )
            values = [str(row.get("text") or row.get("surface") or "") for row in rows]
    else:
        values = [line.rstrip("\r\n") for line in path.open(encoding="utf-8")]
    values = [value for value in values if value]
    return values if limit is None else values[:limit]


def _metadata() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "gil_disabled": bool(getattr(sys, "_is_gil_enabled", lambda: True)() is False),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "pymecari_native_lib": os.environ.get("PYMECARI_NATIVE_LIB"),
    }


def _cold(model: str, text: str) -> dict[str, Any]:
    start = time.perf_counter()
    from pymecari import Analyzer  # noqa: PLC0415 - worker imports the selected environment

    with Analyzer(model, offline=True) as analyzer:
        value = analyzer.reading(text)
    return {"seconds": time.perf_counter() - start, "reading_length": len(value)}


def _warm(model: str, texts: list[str], threads: int, repeat: int) -> dict[str, Any]:
    from pymecari import Analyzer  # noqa: PLC0415 - worker imports the selected environment

    init_start = time.perf_counter()
    with Analyzer(model, offline=True) as analyzer:
        init_s = time.perf_counter() - init_start
        # One call is excluded from the timed samples so mmap and lookup caches
        # are warmed consistently across versions.
        analyzer.reading_batch(texts[: min(16, len(texts))], num_threads=threads)
        samples = []
        for _ in range(repeat):
            start = time.perf_counter()
            result = analyzer.reading_batch(texts, num_threads=threads)
            elapsed = time.perf_counter() - start
            if len(result) != len(texts):
                raise RuntimeError("reading_batch returned an unexpected row count")
            samples.append(elapsed)
    return {
        "init_seconds": init_s,
        "seconds": samples,
        "median_seconds": statistics.median(samples),
        "rows_per_second": len(texts) / statistics.median(samples),
    }


def _run_worker(args: argparse.Namespace) -> None:
    if args.worker_cold:
        print(json.dumps(_cold(args.model, args.text), ensure_ascii=False))
        return
    raise SystemExit("unknown worker mode")


def _cold_subprocess(model: str, text: str) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker-cold",
        "--model",
        model,
        "--text",
        text,
    ]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--model", default="prons_pitch")
    parser.add_argument("--threads", default="1,2,4,8")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--limit", type=int, default=165)
    parser.add_argument("--out", type=Path, required=False)
    parser.add_argument("--worker-cold", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--text", default="東京へ行く。", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker_cold:
        _run_worker(args)
        return
    if args.input is None:
        parser.error("--input is required")
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    values = _texts(args.input, args.limit)
    if not values:
        parser.error("the input contains no non-empty text")
    thread_values = [int(value) for value in args.threads.split(",") if value]
    if not thread_values or any(value < 1 for value in thread_values):
        parser.error("--threads must contain positive integers")
    cold_samples = [_cold_subprocess(args.model, values[0]) for _ in range(args.repeat)]
    result: dict[str, Any] = {
        "schema": "pymecari-v070-perf-v1",
        "metadata": _metadata(),
        "model": args.model,
        "input": str(args.input),
        "rows": len(values),
        "characters": sum(map(len, values)),
        "repeat": args.repeat,
        "cold_seconds": [sample["seconds"] for sample in cold_samples],
        "cold_median_seconds": statistics.median(sample["seconds"] for sample in cold_samples),
        "warm": {
            str(threads): _warm(args.model, values, threads, args.repeat)
            for threads in thread_values
        },
    }
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)


if __name__ == "__main__":
    main()
