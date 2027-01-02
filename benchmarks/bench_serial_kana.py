"""Compare two installed wheels on Linux, one pronunciation per Python call.

Install each wheel in a separate directory and cache the prons model first.
Example (each input is one UTF-8 sentence per line):

    python benchmarks/bench_serial_kana.py --cpu 6 --reference old --candidate new \
        --warmup warm.txt --input jsut.txt --out serial.json

Keep this separate from throughput tests using batches or simultaneous clients.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROLES = ("reference", "candidate")


def digest(rows: list[str]) -> str:
    """Include record boundaries even for empty or multi-line output."""
    h = hashlib.sha256()
    for row in rows:
        data = row.encode("utf-8")
        h.update(len(data).to_bytes(8, "big"))
        h.update(data)
    return h.hexdigest()


def inputs(warmup: Path, corpus: Path) -> tuple[list[str], list[str]]:
    warm = warmup.read_text(encoding="utf-8").splitlines()
    rows = corpus.read_text(encoding="utf-8").splitlines()
    if not warm or not rows or not all(t.strip() for t in warm + rows):
        raise ValueError("Both files must contain nonblank sentences")
    if len(set(warm + rows)) != len(warm) + len(rows):
        raise ValueError("Duplicate sentence within or across input files")
    return warm, rows


def measure(root: Path, warmup: Path, corpus: Path, cpu: int) -> dict:
    import resource  # noqa: PLC0415

    os.sched_setaffinity(0, {cpu})
    root = root.resolve(strict=True)
    sys.path.insert(0, str(root))
    from pymecari import Analyzer, _native  # noqa: PLC0415

    warm, rows = inputs(warmup, corpus)
    start = time.perf_counter_ns()
    with Analyzer("prons", offline=True) as analyzer:
        call = analyzer.pronunciation
        ready = time.perf_counter_ns()
        call(warm[0])
        first = time.perf_counter_ns()
        for row in warm[1:]:
            call(row)
        begin = time.perf_counter_ns()
        result = [call(row) for row in rows]
        elapsed = time.perf_counter_ns() - begin
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        latencies = []
        for row, expected in zip(rows, result, strict=True):
            t = time.perf_counter_ns()
            actual = call(row)
            latencies.append(time.perf_counter_ns() - t)
            if actual != expected:
                raise ValueError("Output changed in the latency pass")
        lib = Path(_native.load_library()._name).resolve()
        if not lib.is_relative_to(root) or not Path(_native.__file__).resolve().is_relative_to(
            root
        ):
            raise ValueError("Loaded a different installation")
        model = Path(analyzer.model_info.path)
        return {
            "input": digest(rows),
            "warmup": digest(warm),
            "output": digest(result),
            "native": hashlib.sha256(lib.read_bytes()).hexdigest(),
            "model": hashlib.sha256(model.read_bytes()).hexdigest(),
            "rows": len(rows),
            "warmup_rows": len(warm),
            "elapsed_ns": elapsed,
            "sentences_per_s": len(rows) * 1e9 / elapsed,
            "load_ms": (ready - start) / 1e6,
            "first_us": (first - ready) / 1e3,
            "p95_us": sorted(latencies)[(95 * len(rows) - 1) // 100] / 1e3,
            "rss_kib": peak,
        }


def check(expected: dict, sample: dict) -> None:
    for key in ("input", "warmup", "model", "output"):
        if expected[key] != sample[key]:
            raise ValueError(f"{key} differs across runs")


def compare(args: argparse.Namespace) -> dict:
    report = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu": args.cpu,
        "sets": [],
    }
    env = dict(os.environ, PYMECARI_OFFLINE="1", PYMECARI_NUM_THREADS="1")
    env.pop("PYMECARI_NATIVE_LIB", None)
    native = {}
    expected = None
    for first in range(len(ROLES)):
        runs = []
        for i in range(args.repeat):
            for role in ROLES[:: 1 if (i + first) % 2 == 0 else -1]:
                cmd = [
                    sys.executable,
                    "-I",
                    str(Path(__file__).resolve()),
                    "--worker",
                    str(getattr(args, role)),
                    str(args.warmup),
                    str(args.input),
                    str(args.cpu),
                ]
                row = json.loads(subprocess.check_output(cmd, env=env, timeout=300))
                if expected is None:
                    expected = row
                check(expected, row)
                if native.setdefault(role, row["native"]) != row["native"]:
                    raise ValueError(f"{role} binary changed")
                runs.append({"role": role, **row})
        report["sets"].append(runs)
        for role in ROLES:
            rates = [r["sentences_per_s"] for r in runs if r["role"] == role]
            print(f"Set {first + 1} {role}: {statistics.median(rates):.1f} sentences/s", flush=True)
    return report


def main() -> None:
    if sys.argv[1:2] == ["--worker"]:
        print(
            json.dumps(
                measure(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), int(sys.argv[5]))
            )
        )
        return
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "candidate", "warmup", "input", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--repeat", default=8, type=int)
    args = parser.parse_args()
    if args.repeat <= 0 or args.repeat % 2:
        parser.error("--repeat must be a positive even number")
    if not sys.platform.startswith("linux") or args.cpu not in os.sched_getaffinity(0):
        parser.error("Use an available logical CPU on Linux")
    if args.out.exists():
        parser.error("Choose a new output file")
    data = compare(args)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)


if __name__ == "__main__":
    main()
