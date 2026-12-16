"""Throughput and memory of K worker processes x T native threads (S11).

pymecari is an unofficial, community-maintained binding for Google Mecari.

  PYTHONPATH=src python benchmarks/bench_multiprocess.py --corpus synth-100000.txt \
      --layouts 1x24,2x12,4x6,6x4,8x3,12x2 --output result --out results.json

The corpus is split into K contiguous shards; worker k analyzes shard k with
``Analyzer.analyze_iter(num_threads=T, output=...)`` and serializes each result
as JSON (like ``pymecari preprocess``) to /dev/null, so the per-record Python
work of a real pipeline is included. The wall time covers model loading too
(every worker loads the model, as separate processes would). While the workers
run, the parent samples the total PSS (Linux, ``/proc/<pid>/smaps_rollup``).
Order across shards is preserved by concatenating shard outputs.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

MiB = 1024 * 1024

_WORKER = r"""
import json, os, sys, time
from pymecari import Analyzer
corpus, start, stop, threads, output = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
with open(corpus, encoding="utf-8") as f:
    texts = f.read().split("\n")
if texts and texts[-1] == "":
    texts.pop()
texts = texts[start:stop]
t0 = time.perf_counter()
a = Analyzer(os.environ.get("BENCH_MODEL", "prons_pitch"))
t1 = time.perf_counter()
n = 0
with open(os.devnull, "w", encoding="utf-8") as sink:
    for text, r in zip(texts, a.analyze_iter(texts, num_threads=threads, output=output)):
        if output == "pron":
            rec = {"text": text, "pron": r}
        else:
            rec = {"text": text, "pron": r.pron,
                   "accent": [[p.pron, p.accent_type] for p in r.accent_phrases]}
        sink.write(json.dumps(rec, ensure_ascii=False) + "\n")
        n += 1
t2 = time.perf_counter()
print(json.dumps({"n": n, "load_s": t1 - t0, "analyze_s": t2 - t1}))
"""


def _pss(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="utf-8") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def run_layout(corpus: Path, total: int, k: int, t: int, output: str, model: str) -> dict[str, Any]:
    env = dict(os.environ, BENCH_MODEL=model)
    env.setdefault("PYMECARI_OFFLINE", "1")
    bounds = [total * i // k for i in range(k + 1)]
    t0 = time.perf_counter()
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _WORKER, str(corpus), str(bounds[i]), str(bounds[i + 1]),
             str(t), output],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        for i in range(k)
    ]
    peak = 0
    stop = threading.Event()

    def sample() -> None:
        nonlocal peak
        while not stop.is_set():
            vals = [_pss(p.pid) for p in procs if p.poll() is None]
            if vals and all(v is not None for v in vals):
                peak = max(peak, sum(v for v in vals if v is not None))
            stop.wait(0.5)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    reports = []
    for p in procs:
        out, _ = p.communicate()
        if p.returncode != 0:
            raise RuntimeError(f"worker failed with {p.returncode}")
        reports.append(json.loads(out.strip().splitlines()[-1]))
    wall = time.perf_counter() - t0
    stop.set()
    sampler.join()
    n = sum(r["n"] for r in reports)
    assert n == total, (n, total)
    return {
        "procs": k,
        "threads": t,
        "output": output,
        "texts": n,
        "wall_s": wall,
        "texts_per_s": n / wall,
        "max_load_s": max(r["load_s"] for r in reports),
        "peak_pss_mib_total": peak / MiB if peak else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--layouts", default="1x24,2x12,4x6,6x4,8x3,12x2,24x1")
    ap.add_argument("--output", choices=("result", "pron"), default="result")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    with open(args.corpus, encoding="utf-8") as f:
        total = len(f.read().split("\n")) - 1
    res: dict[str, Any] = {"env": C.environment_info(), "corpus": str(args.corpus),
                           "model": args.model, "runs": []}
    for _ in range(args.repeat):
        for layout in args.layouts.split(","):
            k, t = (int(x) for x in layout.split("x"))
            r = run_layout(args.corpus, total, k, t, args.output, args.model)
            res["runs"].append(r)
            print(json.dumps(r), flush=True)
    if args.out:
        C.write_json(args.out, res)


if __name__ == "__main__":
    main()
