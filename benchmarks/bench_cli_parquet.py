"""Measure a single streaming CLI run and verify every output ID, with bounded RAM."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from itertools import zip_longest
from pathlib import Path

import pyarrow.parquet as pq


def rows(path: Path, column: str):
    with pq.ParquetFile(path) as file:
        for batch in file.iter_batches(columns=["id", column], batch_size=4096):
            yield from zip(batch[0].to_pylist(), batch[1].to_pylist(), strict=True)


def verify(source: Path, output: Path) -> tuple[int, int, int]:
    count = chars = empty = 0
    for pair in zip_longest(rows(source, "text"), rows(output, "pron")):
        before, after = pair
        if before is None or after is None or before[0] != after[0]:
            raise ValueError(f"ID or count mismatch at row {count}")
        if not isinstance(after[1], str):
            raise ValueError(f"missing pronunciation at row {count}")
        count += 1
        chars += len(before[1])
        empty += not after[1]
    return count, chars, empty


def main() -> None:
    import psutil

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--model", default="prons")
    args = parser.parse_args()
    if (
        args.output.exists()
        or args.report.exists()
        or args.report.resolve() == args.output.resolve()
    ):
        parser.error("choose new, distinct output files")
    cmd = [
        sys.executable,
        "-m",
        "pymecari",
        "preprocess",
        str(args.source),
        "-o",
        str(args.output),
        "--model",
        args.model,
        "--fields",
        "pron",
        "--threads",
        str(args.threads),
        "--workers",
        str(args.workers),
        "--batch-size",
        "512",
        "--checkpoint-every",
        "10000",
    ]
    start = time.perf_counter()
    peak = processes = 0
    cpu = {}
    with subprocess.Popen(cmd) as process:
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                group = [parent, *parent.children(recursive=True)]
                processes = max(processes, len(group))
                rss = 0
                for member in group:
                    rss += member.memory_info().rss
                    times = member.cpu_times()
                    cpu[member.pid] = times.user + times.system
                peak = max(peak, rss)
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.5)
        if process.returncode:
            raise SystemExit(process.returncode)
    elapsed = time.perf_counter() - start
    count, chars, empty = verify(args.source, args.output)
    result = dict(
        platform=platform.platform(),
        cpu=platform.processor(),
        python=platform.python_version(),
        logical=os.cpu_count(),
        physical=psutil.cpu_count(logical=False),
        memory=psutil.virtual_memory().total,
        model=args.model,
        fields=["pron"],
        workers=args.workers,
        threads=args.threads,
        batch=512,
        seconds=elapsed,
        rows=count,
        chars=chars,
        rows_s=count / elapsed,
        chars_s=chars / elapsed,
        empty=empty,
        missing=0,
        ordered_ids=True,
        peak_sum_rss_bytes=peak,
        sampled_processes=processes,
        sample_interval_s=0.5,
        sampled_cpu_core_equivalents=sum(cpu.values()) / elapsed,
        output_bytes=args.output.stat().st_size,
    )
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
