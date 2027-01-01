"""Throughput and memory of ``pymecari preprocess --workers K -t T`` (A07 / A02).

pymecari is an unofficial, community-maintained binding for Google Mecari.

  PYTHONPATH=src python benchmarks/bench_preprocess_workers.py \
      --corpus benchmarks/data/generated/synth-100000.txt \
      --layouts 0x24,1x24,2x12,4x6,6x4,8x3,auto --fields pron,accent --repeat 3 \
      --out results-workers.json

A layout ``KxT`` runs ``preprocess --workers K -t T``; ``0xT`` is a single-process
run without ``--workers`` (the reference: every other output must be byte-identical
to it, which is checked); ``auto`` runs ``--workers auto`` without ``-t``. The wall
time is the whole command (model loading, shard boundaries, merge included). While
it runs, the total PSS and the largest RSS of the command's process tree are sampled
every 0.5 s (Linux ``/proc``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

MiB = 1024 * 1024


def _children(pid: int) -> list[int]:
    out: list[int] = []
    try:
        for tid in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{tid}/children", encoding="ascii") as f:
                out += [int(x) for x in f.read().split()]
    except OSError:
        pass
    return out


def _tree(pid: int) -> list[int]:
    pids, todo = [], [pid]
    while todo:
        p = todo.pop()
        pids.append(p)
        todo += _children(p)
    return pids


def _memory(pid: int) -> tuple[int, int] | None:
    """(PSS, RSS) of one process in bytes."""
    pss = rss = None
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="ascii") as f:
            for line in f:
                if line.startswith("Pss:"):
                    pss = int(line.split()[1]) * 1024
                elif line.startswith("Rss:"):
                    rss = int(line.split()[1]) * 1024
    except OSError:
        return None
    return (pss, rss) if pss is not None and rss is not None else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_layout(corpus: Path, layout: str, fields: str, model: str, workdir: Path) -> dict[str, Any]:
    out = workdir / f"out-{layout}.jsonl"
    cmd = [sys.executable, "-m", "pymecari", "preprocess", str(corpus), "-o", str(out)]
    cmd += ["--fields", fields, "-m", model, "--overwrite", "--no-meta"]
    workers: int | str | None
    if layout == "auto":
        workers, threads = "auto", None
        cmd += ["--workers", "auto"]
    else:
        k, t = (int(x) for x in layout.split("x"))
        workers, threads = (k or None), t
        cmd += ["-t", str(t)] + (["--workers", str(k)] if k else [])
    env = dict(os.environ)
    env.setdefault("PYMECARI_OFFLINE", "1")
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, env=env, stderr=subprocess.PIPE, text=True)
    peak_pss = peak_rss = 0
    stop = threading.Event()

    def sample() -> None:
        nonlocal peak_pss, peak_rss
        while not stop.is_set():
            mems = [m for m in (_memory(p) for p in _tree(proc.pid)) if m is not None]
            if mems:
                peak_pss = max(peak_pss, sum(m[0] for m in mems))
                peak_rss = max(peak_rss, max(m[1] for m in mems))
            stop.wait(0.5)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    _, err = proc.communicate()
    wall = time.perf_counter() - t0
    stop.set()
    sampler.join()
    if proc.returncode != 0:
        raise RuntimeError(f"{layout}: status {proc.returncode}\n{err}")
    with open(out, "rb") as f:
        records = sum(1 for _ in f)
    return {
        "layout": layout,
        "workers": workers,
        "threads": threads,
        "fields": fields,
        "records": records,
        "wall_s": wall,
        "records_per_s": records / wall,
        "peak_pss_mib_total": peak_pss / MiB if peak_pss else None,
        "peak_rss_mib_one_process": peak_rss / MiB if peak_rss else None,
        "sha256": _sha256(out),
        "summary": [line for line in err.splitlines() if "done:" in line][-1:],
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--fields", default="pron,accent")
    ap.add_argument("--layouts", default="0x24,1x24,2x12,4x6,6x4,8x3,auto")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--workdir", type=Path, default=None, help="where outputs go (default: tmp)")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    res: dict[str, Any] = {
        "env": C.environment_info(),
        "corpus": str(args.corpus),
        "corpus_sha256": _sha256(args.corpus),
        "model": args.model,
        "runs": [],
    }
    with tempfile.TemporaryDirectory(dir=args.workdir) as tmp:
        reference: str | None = None
        for _ in range(args.repeat):
            for layout in args.layouts.split(","):
                r = run_layout(args.corpus, layout, args.fields, args.model, Path(tmp))
                (Path(tmp) / f"out-{layout}.jsonl").unlink()
                reference = reference or r["sha256"]
                r["identical_to_first"] = r["sha256"] == reference
                res["runs"].append(r)
                print(json.dumps(r, ensure_ascii=False), flush=True)
    if not all(r["identical_to_first"] for r in res["runs"]):
        print("ERROR: outputs differ between layouts", file=sys.stderr)
        sys.exit(1)
    if args.out:
        C.write_json(args.out, res)


if __name__ == "__main__":
    main()
