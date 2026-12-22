"""Real ENOSPC + recovery on an isolated Linux tmpfs (mount permission required).

Mounts only a newly created temporary directory. A reservation fills most of the
filesystem; removing that reservation permits recovery without losing staging.
Never fills a host filesystem or changes an existing mount. Model cache and
input generation are outside the test mount. Uses the repeated public-domain
ITA workload; this is a fault test, not an independent-corpus speed benchmark.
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

import _common as C
from bench_columnar import generate, sha256, validate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=100000)
    args = parser.parse_args()
    if sys.platform != "linux" or args.rows < 10000:
        parser.error("Linux and at least 10000 rows required")
    from pymecari import _native, models

    models.ensure_model_bin("prons")
    with tempfile.TemporaryDirectory(prefix="pymecari-enospc-") as directory:
        work = Path(directory).resolve()
        mount = work / "volume"
        mount.mkdir()
        source, reference = work / "input.parquet", work / "reference.parquet"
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
            "2",
            "--threads",
            "2",
            "--batch-size",
            "128",
            "--checkpoint-every",
            "500",
        ]
        env = dict(os.environ, PYMECARI_OFFLINE="1", LC_ALL="C")
        subprocess.run(
            ["mount", "-t", "tmpfs", "-o", "size=128m,nodev,nosuid,noexec", "tmpfs", str(mount)],
            check=True,
            timeout=30,
        )
        try:
            assert mount.is_mount() and mount.parent == work
            reservation = mount / "reservation"
            with reservation.open("wb") as stream:
                block = bytes(1 << 20)
                for _ in range(124):
                    stream.write(block)
            output = mount / "output.parquet"
            failed = subprocess.run(
                [*common, "-o", str(output)],
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
            assert failed.returncode != 0, "test did not exhaust the mount"
            assert "No space left" in failed.stderr or "Errno 28" in failed.stderr
            assert not output.exists(), "partial final output was published"
            checkpoints = list(mount.rglob("*.ckpt.json"))
            committed = sum(json.loads(p.read_text())["records"] for p in checkpoints)
            assert committed > 0, "no committed work to exercise recovery"
            reservation.unlink()
            started = time.perf_counter()
            resumed = subprocess.run(
                [*common, "-o", str(output), "--resume"],
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
            assert resumed.returncode == 0, "recovery failed; inspect locally"
            resume_s = time.perf_counter() - started
            subprocess.run(
                [*common, "-o", str(reference)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=300,
            )
            validate(source, output, args.rows)
            digest = sha256(output)
            assert digest == sha256(reference)
            environment = C.environment_info()
            environment.pop("python_executable", None)
            result = {
                "environment": environment,
                "native": _native.build_info(),
                "dataset": dataset,
                "fault": "real ENOSPC on isolated tmpfs",
                "mount_mib": 128,
                "reservation_mib": 124,
                "failure_exit_code": failed.returncode,
                "records_checkpointed_before_resume": committed,
                "resume_to_completion_s": resume_s,
                "byte_identical": True,
                "all_rows_verified": True,
                "sha256": digest,
                "source_files_sha256": {
                    name: sha256(Path(name))
                    for name in (
                        "src/pymecari/cli.py",
                        "src/pymecari/_parallel.py",
                        "src/pymecari/_arrow_io.py",
                        "benchmarks/bench_disk_full.py",
                    )
                },
            }
            C.write_json(args.out, result)
            print(json.dumps(result, ensure_ascii=False))
        finally:
            # If unmount fails, do not let TemporaryDirectory delete a mounted tree.
            unmounted = subprocess.run(["umount", str(mount)], timeout=30)
            if unmounted.returncode:
                os._exit(1)


if __name__ == "__main__":
    main()
