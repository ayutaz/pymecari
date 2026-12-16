"""Model load time and memory across processes: XZ vs memory-mapped .bin.

pymecari is an unofficial, community-maintained binding for Google Mecari.

  PYTHONPATH=src python benchmarks/bench_init_memory.py --model prons_pitch \
      --init-runs 7 --procs 1,2,4,8 --out results.json

* init: ``Analyzer(model)`` in a fresh process, ``--init-runs`` times per mode
  (the page cache is warm after the first run; the first run is reported apart).
* memory: K worker processes each create an Analyzer, analyze a few texts and
  report RSS, USS (private memory, psutil) and, on Linux, PSS (``/proc/self/smaps_rollup``: shared pages are
  divided between the processes that map them). Total PSS is the memory the K
  processes really use together.

Modes: ``xz`` (``PYMECARI_MMAP=0``: decompress the .bin.xz into private memory)
and ``mmap`` (map the verified uncompressed .bin; needs ABI minor >= 2).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

MiB = 1024 * 1024
TEXTS = ["今日はいい天気です。", "東京都千代田区丸の内1-1-1", "吾輩は猫である。名前はまだ無い。"]

_CHILD_INIT = r"""
import json, sys, time
t0 = time.perf_counter()
from pymecari import Analyzer
t1 = time.perf_counter()
a = Analyzer(sys.argv[1])
t2 = time.perf_counter()
a.analyze("今日はいい天気です。")
t3 = time.perf_counter()
print(json.dumps({"import_s": t1 - t0, "init_s": t2 - t1, "first_call_s": t3 - t2,
                  "path": a.model_info.path}))
"""

_CHILD_MEM = r"""
import json, os, sys
from pymecari import Analyzer
a = Analyzer(sys.argv[1])
for t in json.loads(sys.argv[2]):
    a.analyze(t)
def pss():
    try:
        with open("/proc/self/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
import psutil
try:
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
except ImportError:
    peak = psutil.Process().memory_info().peak_wset  # Windows
proc = psutil.Process()
print(json.dumps({"rss": proc.memory_info().rss, "pss": pss(), "peak_rss": peak,
                  "uss": proc.memory_full_info().uss}), flush=True)
sys.stdin.readline()  # stay alive until every worker has reported
"""


def _env(mode: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PYMECARI_MMAP"] = "0" if mode == "xz" else "1"
    env.setdefault("PYMECARI_OFFLINE", "1")
    return env


def bench_init(model: str, mode: str, runs: int) -> dict[str, Any]:
    rows = []
    for _ in range(runs):
        out = subprocess.run(
            [sys.executable, "-c", _CHILD_INIT, model],
            env=_env(mode),
            capture_output=True,
            text=True,
            check=True,
        )
        rows.append(json.loads(out.stdout.strip().splitlines()[-1]))
    warm = rows[1:] or rows
    return {
        "mode": mode,
        "path": rows[0]["path"],
        "first_run_init_ms": rows[0]["init_s"] * 1000,
        "init_ms_median": statistics.median(r["init_s"] for r in warm) * 1000,
        "init_ms_all": [r["init_s"] * 1000 for r in rows],
        "first_call_ms_median": statistics.median(r["first_call_s"] for r in warm) * 1000,
    }


def bench_memory(model: str, mode: str, procs: int) -> dict[str, Any]:
    workers = [
        subprocess.Popen(
            [sys.executable, "-c", _CHILD_MEM, model, json.dumps(TEXTS, ensure_ascii=False)],
            env=_env(mode),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(procs)
    ]
    reports = []
    for w in workers:
        assert w.stdout is not None
        reports.append(json.loads(w.stdout.readline()))
    # PSS divides shared pages by the number of mappers: read it while all are alive.
    time.sleep(0.2)
    for w in workers:
        assert w.stdin is not None
        w.stdin.write("\n")
        w.stdin.flush()
        w.wait(timeout=60)
    pss = [r["pss"] for r in reports if r["pss"] is not None]
    return {
        "mode": mode,
        "procs": procs,
        "rss_mib_per_proc_median": statistics.median(r["rss"] for r in reports) / MiB,
        "peak_rss_mib_per_proc_median": statistics.median(r["peak_rss"] for r in reports) / MiB,
        "rss_mib_total": sum(r["rss"] for r in reports) / MiB,
        "uss_mib_total": sum(r["uss"] for r in reports) / MiB,
        "pss_mib_total": sum(pss) / MiB if len(pss) == procs else None,
        "pss_mib_per_proc": sum(pss) / MiB / procs if len(pss) == procs else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--modes", default="xz,mmap")
    ap.add_argument("--init-runs", type=int, default=7)
    ap.add_argument("--procs", default="1,2,4,8")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    modes = args.modes.split(",")
    res: dict[str, Any] = {"model": args.model, "env": C.environment_info(), "init": [], "memory": []}
    for _round in range(2 if args.init_runs > 0 else 0):  # alternate modes (A/B/A/B)
        for mode in modes:
            r = bench_init(args.model, mode, args.init_runs)
            r["round"] = _round
            res["init"].append(r)
            print(json.dumps(r))
    for k in (int(x) for x in args.procs.split(",")):
        for mode in modes:
            r = bench_memory(args.model, mode, k)
            res["memory"].append(r)
            print(json.dumps(r))
    if args.out:
        C.write_json(args.out, res)


if __name__ == "__main__":
    main()
