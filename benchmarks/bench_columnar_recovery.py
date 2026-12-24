"""Measure an actual killed-parent Parquet run and byte-identical recovery.

Uses bench_columnar's bounded ITA-based generator and all-row validator. Model
downloads and generation are outside the timers. Only this command's own parent
and workers are stopped. No cache is used. Run after other benchmarks/tests stop.

    PYTHONPATH=src python benchmarks/bench_columnar_recovery.py --rows 1000000 \
        --workers 4 --threads 6 --out benchmarks/results/recovery-1m.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

import _common as C
from bench_columnar import generate, sha256, validate


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rows", type=int, default=1000000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--threads", type=int, default=6)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--fault", choices=("parent", "worker"), default="parent")
    args = ap.parse_args()
    if min(args.rows, args.workers, args.threads) < 1:
        ap.error("counts must be positive")
    from pymecari import _native, _parallel, models

    models.ensure_model_bin("prons")
    env = dict(os.environ, PYMECARI_OFFLINE="1")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source, output, reference = [
            work / f"{x}.parquet" for x in ("input", "output", "reference")
        ]
        dataset = generate(source, args.rows, 1000)
        common = [
            sys.executable,
            "-m",
            "pymecari",
            "preprocess",
            str(source),
            "--model",
            "prons",
            "--fields",
            "pron",
            "--workers",
            str(args.workers),
            "--threads",
            str(args.threads),
            "--checkpoint-every",
            "1000",
            "--batch-size",
            "256",
        ]
        parts = _parallel.parts_dir(output)
        with (work / "interrupted.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen([*common, "-o", str(output)], stderr=log, env=env)
            children: list[psutil.Process] = []
            started = time.perf_counter()
            try:
                deadline = time.monotonic() + 120
                while process.poll() is None and time.monotonic() < deadline:
                    if list(parts.glob("part-*.ckpt.json")):
                        break
                    time.sleep(0.05)
                if process.poll() is not None or not list(parts.glob("part-*.ckpt.json")):
                    raise RuntimeError("run ended or did not checkpoint before the kill deadline")
                children = psutil.Process(process.pid).children(recursive=True)
                if args.fault == "parent":
                    process.kill()  # SIGKILL / TerminateProcess: no parent cleanup
                else:
                    # multiprocessing also creates a resource tracker; kill an
                    # actual spawned analysis worker, not that helper process.
                    workers = [c for c in children if "spawn_main" in " ".join(c.cmdline())]
                    if not workers:
                        raise RuntimeError("no native analysis worker found")
                    workers[0].kill()
                process.wait(timeout=30)
                assert process.returncode != 0
                killed_after = time.perf_counter() - started
                stopped = time.perf_counter()
                deadline = time.monotonic() + 120
                while _parallel._busy_shard_locks(parts):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("workers did not release locks after injected failure")
                    time.sleep(0.05)
                cleanup_s = time.perf_counter() - stopped
                committed = sum(
                    json.loads(p.read_text("utf-8"))["records"]
                    for p in parts.glob("part-*.ckpt.json")
                )
                assert 0 < committed < args.rows
                assert not output.exists()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=30)
                # On failures, close only captured children of this owned process.
                for child in children:
                    try:
                        child.wait(timeout=5)
                    except psutil.TimeoutExpired:
                        child.kill()
                    except psutil.Error:
                        pass
        with (work / "resume.log").open("w", encoding="utf-8") as log:
            started = time.perf_counter()
            subprocess.run(
                [*common, "-o", str(output), "--resume"],
                stderr=log,
                env=env,
                check=True,
                timeout=1200,
            )
            resume_s = time.perf_counter() - started
        with (work / "reference.log").open("w", encoding="utf-8") as log:
            started = time.perf_counter()
            subprocess.run(
                [*common, "-o", str(reference)], stderr=log, env=env, check=True, timeout=1200
            )
            uninterrupted_s = time.perf_counter() - started
        validate(source, output, args.rows)
        output_sha = sha256(output)
        assert output_sha == sha256(reference)
        meta = json.loads(output.with_name(output.name + ".meta.json").read_text("utf-8"))
        assert meta["records"] == args.rows and meta["errors"] == 0
        environment = C.environment_info()
        environment.pop("python_executable", None)
        result = {
            "environment": environment,
            "dataset": dataset,
            "native": _native.build_info(),
            "workers": args.workers,
            "threads": args.threads,
            "fault": f"{args.fault} hard kill",
            "killed_after_s": killed_after,
            "worker_lock_release_after_parent_exit_s": cleanup_s,
            "records_checkpointed_before_resume": committed,
            "resume_to_completion_s": resume_s,
            "uninterrupted_s": uninterrupted_s,
            "sha256": output_sha,
            "all_rows_verified": True,
            "byte_identical": True,
            "errors": meta["errors"],
            "cache": False,
            "source_files_sha256": {
                name: sha256(Path(name))
                for name in (
                    "src/pymecari/cli.py",
                    "src/pymecari/_parallel.py",
                    "src/pymecari/_arrow_io.py",
                    "benchmarks/bench_columnar_recovery.py",
                )
            },
        }
        C.write_json(args.out, result)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
