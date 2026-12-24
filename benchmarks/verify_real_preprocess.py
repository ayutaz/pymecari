"""Verify ordered Parquet preprocessing and resume on a real local corpus.

This is a correctness harness, not a throughput benchmark.  It runs the
existing ``pymecari preprocess`` CLI, compares complete output hashes, and
injects one parent interruption before resuming from the checkpoint.  The
original corpus is never modified or uploaded; a bounded prefix may be copied.
Use a new, empty output directory for each run.

Example (after the native build succeeds)::

    PYTHONPATH=src python benchmarks/verify_real_preprocess.py \
      --input .cache/v050/wiki-ja-1m-complete.parquet \
      --output-dir .cache/v050/verify-real-10k --limit 10000

Repeat with ``--limit 1000000`` for the full local corpus.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pyarrow as pa
import pyarrow.parquet as pq

from pymecari import _parallel


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def command(  # noqa: PLR0913
    input_path: Path,
    output: Path,
    *,
    workers: int | None,
    threads: int,
    limit: int | None,
    model: str,
    fields: str,
    resume: bool = False,
) -> list[str]:
    args = [
        sys.executable,
        "-m",
        "pymecari",
        "preprocess",
        str(input_path),
        "-o",
        str(output),
        "--model",
        model,
        "--fields",
        fields,
        "--threads",
        str(threads),
        "--batch-size",
        "256",
        "--checkpoint-every",
        "1000",
        "--overwrite",
    ]
    if limit is not None:
        args[args.index("--overwrite") : args.index("--overwrite")] = ["--limit", str(limit)]
    if workers is not None:
        args.extend(("--workers", str(workers)))
    if resume:
        args.append("--resume")
    return args


def run(args: list[str], *, env: dict[str, str], timeout: int = 1800) -> None:
    subprocess.run(args, check=True, env=env, timeout=timeout)


def bounded_input(input_path: Path, output: Path, limit: int) -> Path:
    """Materialize a bounded Parquet prefix because CLI workers reject --limit."""
    metadata = pq.ParquetFile(input_path).metadata
    if metadata.num_rows <= limit:
        return input_path
    if output.exists():
        raise FileExistsError(f"refusing to replace an existing prefix: {output}")
    schema = pq.ParquetFile(input_path).schema_arrow
    remaining = limit
    with pq.ParquetWriter(output, schema) as writer:
        for batch in pq.ParquetFile(input_path).iter_batches(batch_size=4096):
            if remaining <= 0:
                break
            table = pa.Table.from_batches([batch])
            if table.num_rows > remaining:
                table = table.slice(0, remaining)
            writer.write_table(table)
            remaining -= table.num_rows
    if remaining:
        raise RuntimeError(f"input has fewer than {limit} records")
    return output


def wait_for_checkpoint(parts: Path, process: subprocess.Popen[bytes], timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        if list(parts.glob("part-*.ckpt.json")):
            return
        time.sleep(0.1)
    raise RuntimeError("preprocess did not create a checkpoint before the deadline")


def kill_and_resume(
    input_path: Path,
    output: Path,
    *,
    env: dict[str, str],
    workers: int,
    threads: int,
    model: str,
    fields: str,
) -> tuple[str, int]:
    parts = output.with_name(output.name + ".parts")
    output.parent.mkdir(parents=True, exist_ok=True)
    interrupted_log = output.with_name(output.name + ".interrupted.log")
    log = interrupted_log.open("wb")
    process = subprocess.Popen(
        command(
            input_path,
            output,
            workers=workers,
            threads=threads,
            limit=None,
            model=model,
            fields=fields,
        ),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=log,
    )
    children: list[psutil.Process] = []
    try:
        wait_for_checkpoint(parts, process, timeout=180)
        if process.poll() is not None:
            raise RuntimeError("preprocess exited before interruption")
        children = psutil.Process(process.pid).children(recursive=True)
        if os.name == "posix":
            os.kill(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=60)
        if process.returncode == 0:
            raise RuntimeError("interrupted preprocess unexpectedly succeeded")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=60)
        for child in children:
            with contextlib.suppress(psutil.Error):
                child.kill()
        if children:
            _, alive = psutil.wait_procs(children, timeout=60)
            for child in alive:
                with contextlib.suppress(psutil.Error):
                    child.kill()
        log.close()
    deadline = time.monotonic() + 60
    while _parallel._busy_shard_locks(parts):
        if time.monotonic() >= deadline:
            raise RuntimeError("owned workers did not release checkpoint locks")
        time.sleep(0.1)

    run(
        command(
            input_path,
            output,
            workers=workers,
            threads=threads,
            limit=None,
            model=model,
            fields=fields,
            resume=True,
        ),
        env=env,
    )
    return sha256(output), len(list(parts.glob("part-*.ckpt.json")))


def prepare_output_dir(path: Path) -> None:
    """Claim a fresh directory; never remove another run's evidence."""
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        raise ValueError("output directory must be empty; choose a new directory")
    with (path / "harness-owner.json").open("x", encoding="utf-8") as stream:
        json.dump({"harness": "verify_real_preprocess", "schema_version": 1}, stream)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=10_000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--model", default="prons")
    parser.add_argument("--fields", default="pron")
    args = parser.parse_args()
    if args.limit < 1 or args.workers < 1 or args.threads < 1:
        parser.error("limit, workers and threads must be positive")
    if not args.input.is_file():
        parser.error(f"input does not exist: {args.input}")
    try:
        prepare_output_dir(args.output_dir)
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))
    env = dict(os.environ, PYMECARI_OFFLINE="1")
    bounded = bounded_input(
        args.input,
        args.output_dir / f"input-prefix-{args.limit}.parquet",
        args.limit,
    )
    effective_limit = pq.ParquetFile(bounded).metadata.num_rows

    sequential = args.output_dir / "sequential.parquet"
    parallel = args.output_dir / "parallel.parquet"
    resumed = args.output_dir / "resumed.parquet"
    run(
        command(
            bounded,
            sequential,
            workers=None,
            threads=1,
            limit=None,
            model=args.model,
            fields=args.fields,
        ),
        env=env,
    )
    run(
        command(
            bounded,
            parallel,
            workers=args.workers,
            threads=args.threads,
            limit=None,
            model=args.model,
            fields=args.fields,
        ),
        env=env,
    )
    sequential_hash = sha256(sequential)
    parallel_hash = sha256(parallel)
    if sequential_hash != parallel_hash:
        raise RuntimeError("sequential and parallel Parquet outputs differ")
    resumed_hash, checkpoint_files = kill_and_resume(
        bounded,
        resumed,
        env=env,
        workers=args.workers,
        threads=args.threads,
        model=args.model,
        fields=args.fields,
    )
    if resumed_hash != sequential_hash:
        raise RuntimeError("resumed Parquet output differs from sequential output")
    result = {
        "input": args.input.name,
        "bounded_input": bounded.name,
        "limit": effective_limit,
        "workers": args.workers,
        "threads": args.threads,
        "model": args.model,
        "fields": args.fields.split(","),
        "sequential_sha256": sequential_hash,
        "parallel_sha256": parallel_hash,
        "resumed_sha256": resumed_hash,
        "checkpoint_files_after_resume": checkpoint_files,
        "all_outputs_byte_identical": True,
        "performance_measured": False,
    }
    report = args.output_dir / "correctness.json"
    report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
