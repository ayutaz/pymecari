"""Bounded Parquet preprocessing benchmark, including the real command's startup/merge.

Requires pyarrow and psutil (benchmark-only dependencies). Example:

    PYTHONPATH=src python benchmarks/bench_columnar.py --rows 10000 --repeat 3 \
        --workers 0,1,2,4,8,16 --threads 1 --out benchmarks/results/columnar-10k.json

0 means no --workers (also works with the --baseline-python 0.3.0 environment).
ITA texts are downloaded at runtime, at the existing pinned public-domain revision.
The rows repeat that small corpus, with empty and concatenated long texts. This
is a storage/scale workload, not one million independently sourced sentences.
--cache measures duplicate-heavy preprocessing, separately from native inference.
All runs include model initialization, schema checks, checkpoints and final merge.
Warmup is a separate untimed command. Inputs/outputs are validated in bounded
batches outside the timed region; source hashes and byte digests are recorded.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil
import pyarrow as pa
import pyarrow.parquet as pq

import _common as C
import ita_corpus


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def dependencies(python: str) -> dict[str, Any]:
    """Record optional dataframe dependencies without importing their runtimes."""
    code = """
import importlib.metadata as m, json, platform
versions = {}
for name in ['pyarrow', 'numpy', 'pandas', 'psutil']:
    try:
        versions[name] = m.version(name)
    except m.PackageNotFoundError:
        versions[name] = None
print(json.dumps({'python': platform.python_version(), 'packages': versions}))
"""
    return json.loads(subprocess.check_output([python, "-c", code], text=True))


def generate(path: Path, rows: int, group_size: int) -> dict[str, Any]:
    items, provenance = ita_corpus.load()
    texts = [x["text"] for x in items]
    schema = pa.schema(
        [
            ("id", pa.int64()),
            ("text", pa.string()),
            ("tags", pa.list_(pa.string())),
            ("meta", pa.struct([("speaker", pa.int16())])),
        ],
        metadata={b"source": b"ITA corpus, repeated; empty and concatenated text variants"},
    )
    characters = 0
    with pq.ParquetWriter(path, schema) as writer:
        for start in range(0, rows, group_size):
            ids = list(range(start, min(rows, start + group_size)))
            sentences = [
                "" if i % 97 == 0 else texts[i % len(texts)] * (8 if i % 23 == 0 else 1)
                for i in ids
            ]
            characters += sum(map(len, sentences))
            writer.write_table(
                pa.table(
                    {
                        "id": ids,
                        "text": sentences,
                        "tags": [None if i % 5 == 0 else ["ja", str(i % 3)] for i in ids],
                        "meta": [None if i % 7 == 0 else {"speaker": i % 4} for i in ids],
                    },
                    schema=schema,
                ),
                row_group_size=group_size,
            )
    return {
        "rows": rows,
        "characters": characters,
        "source": provenance,
        "input_bytes": path.stat().st_size,
        "input_sha256": sha256(path),
    }


def validate(source: Path, output: Path, expected: int) -> None:
    """Check every id, preserved column, null and metadata (without loading all rows)."""
    with pq.ParquetFile(source) as src, pq.ParquetFile(output) as dst:
        assert dst.metadata.num_rows == expected
        columns = src.schema_arrow.names
        assert dst.schema_arrow.metadata == src.schema_arrow.metadata
        assert (
            pa.schema(
                [dst.schema_arrow.field(c) for c in columns], metadata=dst.schema_arrow.metadata
            )
            == src.schema_arrow
        )
        left = src.iter_batches(batch_size=2048, use_threads=False)
        right = dst.iter_batches(batch_size=2048, columns=columns, use_threads=False)
        for a, b in zip(left, right, strict=True):
            assert a.equals(b), "missing/duplicated/reordered/changed input rows"


def command(
    python: str, source: Path, output: Path, args: argparse.Namespace, workers: int | str
) -> list[str]:
    cmd = [
        python,
        "-m",
        "pymecari",
        "preprocess",
        str(source),
        "-o",
        str(output),
        "--model",
        args.model,
        "--fields",
        args.fields,
        "--threads",
        str(args.threads),
        "--batch-size",
        str(args.batch_size),
        "--row-group-size",
        str(args.row_group_size),
        "--checkpoint-every",
        "10000",
        "--overwrite",
        "--progress",
        "10",
    ]
    if workers:
        cmd += ["--workers", str(workers)]
    if args.cache:
        cmd += ["--cache", str(output.with_suffix(".sqlite"))]
    if args.memory_limit:
        cmd += ["--memory-limit", args.memory_limit]
    return cmd


def measure(cmd: list[str], log: Path, baseline: bool) -> dict[str, Any]:
    env = dict(os.environ, PYMECARI_OFFLINE="1")
    if baseline:
        env.pop("PYTHONPATH", None)
        env.pop("PYMECARI_NATIVE_LIB", None)
    samples: list[dict[str, Any]] = []
    latest: dict[int, dict[str, float]] = {}
    start = time.perf_counter()
    with log.open("w", encoding="utf-8") as stderr:
        proc = subprocess.Popen(cmd, env=env, stderr=stderr)
        root = psutil.Process(proc.pid)
        while proc.poll() is None:
            now: dict[str, Any] = {"t_s": time.perf_counter() - start}
            rss, pss, uss = [], [], []
            try:
                tree = [root, *root.children(recursive=True)]
            except psutil.Error:
                tree = [root]
            for p in tree:
                try:
                    mem = p.memory_full_info()
                    rss.append(mem.rss)
                    if hasattr(mem, "pss"):
                        pss.append(mem.pss)
                    if hasattr(mem, "uss"):
                        uss.append(mem.uss)
                    cpu = p.cpu_times()
                    counters = {"cpu_s": cpu.user + cpu.system}
                    if hasattr(p, "io_counters"):
                        io = p.io_counters()
                        counters.update(read_bytes=io.read_bytes, write_bytes=io.write_bytes)
                    latest[p.pid] = counters
                except (psutil.Error, OSError):
                    continue
            now.update(
                rss_max_process=max(rss, default=0),
                pss_total=sum(pss) if pss else None,
                uss_total=sum(uss) if uss else None,
            )
            samples.append(now)
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        wall = time.perf_counter() - start
    if proc.returncode:
        raise RuntimeError(f"preprocess exited {proc.returncode}; see {log.name}")
    return {
        "wall_s": wall,
        "samples": samples,
        "peak_rss_one_process_bytes": max(x["rss_max_process"] for x in samples),
        "peak_pss_total_bytes": max(
            (x["pss_total"] for x in samples if x["pss_total"] is not None), default=None
        ),
        "peak_uss_total_bytes": max(
            (x["uss_total"] for x in samples if x["uss_total"] is not None), default=None
        ),
        "sampled_cpu_s": sum(x["cpu_s"] for x in latest.values()),
        "sampled_read_bytes": sum(x.get("read_bytes", 0) for x in latest.values()),
        "sampled_write_bytes": sum(x.get("write_bytes", 0) for x in latest.values()),
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--rows", type=int, default=10000)
    ap.add_argument(
        "--input-parquet", type=Path, help="use an existing local corpus instead of generated ITA"
    )
    ap.add_argument(
        "--input-provenance", type=Path, help="public provenance JSON for --input-parquet"
    )
    ap.add_argument("--workers", default="0,1,2,4,8,16")
    ap.add_argument(
        "--threads", type=int, default=0, help="0: split usable CPU budget (CLI default)"
    )
    ap.add_argument("--batch-size", type=int, default=1024)
    ap.add_argument("--row-group-size", type=int, default=10000)
    ap.add_argument("--input-row-group-size", type=int, default=1000)
    ap.add_argument("--model", default="prons")
    ap.add_argument("--fields", default="pron")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--cache", action="store_true")
    ap.add_argument("--memory-limit", default=None, help="candidate advisory budget (no baseline)")
    ap.add_argument("--baseline-python", type=Path)
    ap.add_argument("--workdir", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.memory_limit and args.baseline_python:
        ap.error("0.3.0 has no --memory-limit; measure budgets without --baseline-python")
    if (
        args.threads < 0
        or min(
            args.rows, args.repeat, args.batch_size, args.row_group_size, args.input_row_group_size
        )
        < 1
    ):
        ap.error("counts must be positive")
    from pymecari import _cpu, _native, models
    import pymecari

    env = C.environment_info()
    env.pop("python_executable", None)  # public result files contain no local account paths
    source_files = {
        p.name: sha256(p)
        for p in sorted((C.REPO_ROOT / "src/pymecari").glob("*.py"))
        if p.name != "_version.py"
    }
    result = {
        "environment": env,
        "dependencies": {
            "candidate": dependencies(sys.executable),
            "baseline": dependencies(str(args.baseline_python)) if args.baseline_python else None,
        },
        "cpu_budget": _cpu.cpu_report(),
        "version": pymecari.__version__,
        "source_files_sha256": source_files,
        "native": _native.build_info(),
        "model": models.resolve_model(args.model).sha256,
        "pyarrow": pa.__version__,
        "cache": args.cache,
        "fields": args.fields,
        "batch_size": args.batch_size,
        "row_group_size": args.row_group_size,
        "timing": "startup, initialization, processing, checkpoints, assembly; validation excluded",
        "sampling": "0.5s; CPU/I/O counters sampled, short-lived processes may be missed",
        "runs": [],
    }
    with tempfile.TemporaryDirectory(dir=args.workdir) as tmp:
        directory = Path(tmp)
        source = args.input_parquet or directory / "input.parquet"
        if args.input_parquet:
            characters = 0
            with pq.ParquetFile(source) as reader:
                if reader.metadata.num_rows != args.rows:
                    ap.error("--rows must match --input-parquet")
                for batch in reader.iter_batches(
                    batch_size=1024, columns=["text"], use_threads=False
                ):
                    characters += sum(len(text) for text in batch.column(0).to_pylist())
            result["dataset"] = {
                "rows": args.rows,
                "characters": characters,
                "input_bytes": source.stat().st_size,
                "input_sha256": sha256(source),
                "source": json.loads(args.input_provenance.read_text(encoding="utf-8"))
                if args.input_provenance
                else "user-provided local Parquet",
            }
        else:
            result["dataset"] = generate(source, args.rows, args.input_row_group_size)
            result["dataset"]["input_row_group_size"] = args.input_row_group_size
        # Prepare model once, outside all timers; each timed command still initializes it.
        models.ensure_model_bin(args.model)
        warm = directory / "warm.parquet"
        small = directory / "warm-input.parquet"
        with pq.ParquetFile(source) as reader:
            first = next(reader.iter_batches(batch_size=32))
        pq.write_table(pa.Table.from_batches([first]), small)
        measure(command(sys.executable, small, warm, args, 0), directory / "warm.log", False)
        reference: str | None = None
        for repeat in range(args.repeat):
            layouts = [
                ("candidate", "auto" if n == "auto" else int(n)) for n in args.workers.split(",")
            ]
            if args.baseline_python:
                layouts.insert(0 if repeat % 2 == 0 else len(layouts), ("0.3.0", 0))
            for version, workers in layouts:
                output = directory / f"{version}-{workers}.parquet"
                python = str(args.baseline_python) if version == "0.3.0" else sys.executable
                # Empty cache at each repetition; hit counts are reported by the command.
                output.with_suffix(".sqlite").unlink(missing_ok=True)
                measured = measure(
                    command(python, source, output, args, workers),
                    directory / "run.log",
                    version == "0.3.0",
                )
                validate(source, output, args.rows)
                digest = sha256(output)
                reference = reference or digest
                assert digest == reference, "output differs from first layout/version"
                meta = json.loads(output.with_name(output.name + ".meta.json").read_text("utf-8"))
                r = {
                    "version": version,
                    "repeat": repeat,
                    "workers": workers,
                    "threads": args.threads,
                    "effective_threads": meta.get("parallel", {}).get(
                        "threads", args.threads or min(32, _cpu.cpu_report()["usable"])
                    ),
                    "shards": len(meta.get("parallel", {}).get("shards", [])),
                    "effective_workers": meta.get("parallel", {}).get("workers", 0),
                    "memory_plan": meta.get("parallel", {}).get(
                        "memory_plan", meta.get("memory_plan")
                    ),
                    **measured,
                    "records": args.rows,
                    "records_per_s": args.rows / measured["wall_s"],
                    "characters_per_s": result["dataset"]["characters"] / measured["wall_s"],
                    "output_bytes": output.stat().st_size,
                    "sha256": digest,
                    "records_verified": True,
                    "byte_identical_to_first": True,
                    "errors": meta["errors"],
                    "input_errors": meta["input_errors"],
                    "cache_report": [
                        s
                        for s in (directory / "run.log").read_text("utf-8").splitlines()
                        if "cache:" in s
                    ],
                }
                # Strip local cache paths from the reports, retaining hit/miss counts.
                r["cache_report"] = [s.split(" (")[0] for s in r["cache_report"]]
                result["runs"].append(r)
                C.write_json(args.out, result)
                print(json.dumps({k: v for k, v in r.items() if k != "samples"}), flush=True)
                output.unlink()
    fields = [
        "version",
        "workers",
        "threads",
        "repeat",
        "records",
        "wall_s",
        "records_per_s",
        "characters_per_s",
        "peak_rss_one_process_bytes",
        "peak_pss_total_bytes",
        "peak_uss_total_bytes",
        "sha256",
    ]
    with args.out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(result["runs"])
    lines = [
        "# Columnar preprocessing (measured)",
        "",
        f"{args.rows:,} rows; model `{args.model}`; fields `{args.fields}`; cache {args.cache}.",
        "",
        "| Version | Workers | Median seconds (range) | Records/s |",
        "|---|---:|---:|---:|",
    ]
    for version, workers in dict.fromkeys((r["version"], r["workers"]) for r in result["runs"]):
        rs = [
            r["wall_s"]
            for r in result["runs"]
            if (r["version"], r["workers"]) == (version, workers)
        ]
        median = statistics.median(rs)
        lines.append(
            f"| {version} | {workers} | {median:.3f} ({min(rs):.3f}–{max(rs):.3f}) | {args.rows / median:.0f} |"
        )
    args.out.with_suffix(".md").write_text("\n".join(lines) + "\n", "utf-8")


if __name__ == "__main__":
    main()
