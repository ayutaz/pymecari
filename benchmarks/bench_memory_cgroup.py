"""Linux cgroup v2 hard-limit run (requires an already delegated memory controller).

Creates only a uniquely named child cgroup; never changes the parent's controls.
The CLI moves itself into that group before exec; all spawned workers inherit it.
The generator/monitor and prewarmed model cache remain outside the group. Thus a
successful run verifies this warm-cache condition, not arbitrary cold-start OOM
safety. Cleanup stops only processes inside the test's own unique child group.

    PYTHONPATH=src python benchmarks/bench_memory_cgroup.py --rows 1000000 \
        --limit 1GiB --out benchmarks/results/cgroup-1m.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys
import tempfile
import time
import uuid
from pathlib import Path

import _common as C
from bench_columnar import generate, measure, sha256, validate

_LAUNCH = """
import os, sys
from pathlib import Path
Path(sys.argv[1], 'cgroup.procs').write_text(str(os.getpid()), encoding='ascii')
if sys.argv[2]:
    os.environ['PYMECARI_CACHE_DIR'] = sys.argv[2]
os.execv(sys.executable, [sys.executable, *sys.argv[3:]])
"""


def counters(path: Path) -> dict[str, int]:
    return {
        name: int(value) for name, value in (line.split() for line in path.read_text().splitlines())
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rows", type=int, default=1000000)
    ap.add_argument("--limit", default="1GiB")
    ap.add_argument("--cgroup-parent", type=Path, default=Path("/sys/fs/cgroup"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--fresh-model-cache",
        action="store_true",
        help="verify/decompress a private compressed model inside the constrained process",
    )
    args = ap.parse_args()
    if not sys.platform.startswith("linux") or args.rows < 1:
        ap.error("Linux and positive rows are required")
    from pymecari import _memory, _native, models

    parent = args.cgroup_parent.resolve(strict=True)
    if "memory" not in (parent / "cgroup.subtree_control").read_text().split():
        ap.error("parent memory controller is not delegated; no parent controls were changed")
    limit = _memory.parse_bytes(args.limit)
    group = parent / ("pymecari-bench-" + uuid.uuid4().hex)
    group.mkdir()
    assert group.resolve().parent == parent
    try:
        (group / "memory.max").write_text(str(limit), encoding="ascii")
        before = counters(group / "memory.events")
        if not args.fresh_model_cache:
            models.ensure_model_bin("prons")
        compressed = models.ensure_model("prons")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            private_cache = work / "cache"
            if args.fresh_model_cache:
                target = private_cache / "models" / models.MODEL_RELEASE / compressed.name
                target.parent.mkdir(parents=True)
                shutil.copyfile(compressed, target)
                # Only evict this test's private copied file; never drop host caches.
                with target.open("rb") as stream:
                    os.fsync(stream.fileno())
                    os.posix_fadvise(stream.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            source, output = work / "input.parquet", work / "output.parquet"
            dataset = generate(source, args.rows, 1000)
            cmd = [
                sys.executable,
                "-c",
                _LAUNCH,
                str(group),
                str(private_cache) if args.fresh_model_cache else "",
                "-m",
                "pymecari",
                "preprocess",
                str(source),
                "-o",
                str(output),
                "--model",
                "prons",
                "--fields",
                "pron",
                "--workers",
                "auto",
                "--progress",
                "10",
            ]
            measured = measure(cmd, work / "run.log", False)
            validate(source, output, args.rows)
            meta = json.loads(output.with_name(output.name + ".meta.json").read_text("utf-8"))
            after = counters(group / "memory.events")
            assert after["oom_kill"] == before["oom_kill"]
            assert meta["records"] == args.rows and meta["errors"] == 0
            peak_file = group / "memory.peak"
            environment = C.environment_info()
            environment.pop("python_executable", None)
            result = {
                "environment": environment,
                "dataset": dataset,
                "native": _native.build_info(),
                "os_hard_limit_bytes": int((group / "memory.max").read_text()),
                "cgroup_peak_bytes": int(peak_file.read_text()) if peak_file.exists() else None,
                "cgroup_events_before": before,
                "cgroup_events_after": after,
                "parallel": meta["parallel"],
                "measurement": measured,
                "all_rows_verified": True,
                "sha256": sha256(output),
                "cache": False,
                "conditions": (
                    "fresh private compressed-model cache; verification/decompression inside cgroup; "
                    "private file eviction requested; other code/input pages may be warm; "
                    "generator and sampler outside; no general OOM guarantee"
                    if args.fresh_model_cache
                    else "warm model/page cache; generator and sampler outside cgroup; no cold-start or general OOM guarantee"
                ),
                "fresh_model_cache": args.fresh_model_cache,
                "source_files_sha256": {
                    name: sha256(Path(name))
                    for name in (
                        "src/pymecari/cli.py",
                        "src/pymecari/_parallel.py",
                        "src/pymecari/_memory.py",
                        "benchmarks/bench_memory_cgroup.py",
                    )
                },
            }
            C.write_json(args.out, result)
            print(json.dumps(result, ensure_ascii=False))
    finally:
        # The unique group was created above and contains only this CLI's tree.
        assert group.name.startswith("pymecari-bench-") and group.resolve().parent == parent
        processes = group / "cgroup.procs"
        for pid in processes.read_text().split():
            try:
                os.kill(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 10
        while processes.read_text().strip() and time.monotonic() < deadline:
            time.sleep(0.05)
        if processes.read_text().strip():
            (group / "cgroup.kill").write_text("1", encoding="ascii")
            time.sleep(0.1)
        group.rmdir()


if __name__ == "__main__":
    main()
