"""Free-threaded CPython: Python threads vs native threads vs processes (S06).

pymecari is an unofficial, community-maintained binding for Google Mecari.
Standard library only (besides pymecari). Linux / macOS (uses os.wait4 and
resource).

``run`` measures, for one or two interpreters (``--python A[,B]``, e.g. python3.14
and python3.14t), every (api, threads) configuration below and writes JSON +
Markdown:

  py-analyze   Analyzer.analyze() from N Python threads sharing one Analyzer
  py-reading   Analyzer.reading() from N Python threads (pron only, no result objects)
  procs        N processes (multiprocessing "spawn"), each with its own Analyzer,
               calling analyze() on texts[i::N] (the GIL alternative)
  batch        analyze_batch(texts, num_threads=N)
  iter         list(analyze_iter(texts, num_threads=N))
  reading      reading_batch(texts, num_threads=N)
  accent       accent_batch(texts, num_threads=N)
  g2p          g2p_batch(texts, num_threads=N)
  preprocess   `python -m pymecari preprocess --fields pron,accent -t N` end to end
               (process start, model load, reading the input, writing JSONL)

Method:

* Every configuration runs in fresh processes, one per interpreter per round.
  With two interpreters the order alternates per round (A B, B A, ...) to reduce
  drift. ``uptime`` load (os.getloadavg) is recorded before every process.
* In-process APIs: model load, a global warm-up (analyze_batch over the whole
  corpus with the default thread count: fills the native lookup tables), one
  warm-up repetition of the configuration on 25 % of the corpus, then measured
  repetitions of the whole corpus until --min-time seconds and at least --reps
  repetitions. ``preprocess``: one process per repetition, all timed.
* CPU time = user + sys of the whole process (all threads) per repetition
  (``procs``: the sum over the workers). Peak RSS = ``ru_maxrss`` of the process
  (``procs``: the sum over the workers; shared pages are counted once per process).
* Python threads take chunks of 8 texts from a shared queue (dynamic balance).

  PYTHONPATH=src python benchmarks/bench_freethreaded.py run \
      --python python3.14,python3.14t --corpus benchmarks/data/generated/synth-10000.txt \
      --limit 2000 --out-json ft-314.json --out-md ft-314.md

``micro`` (run it with each interpreter) measures per-call costs with a fixed total
amount of work split over N Python threads: an empty ctypes call (releasing the GIL
like every pymecari call, and through PYFUNCTYPE, which keeps it), analyze_raw of an
empty text, and JSON decode / result construction without native calls. ``report`` merges several ``run`` JSON files
into one Markdown summary.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import resource
import statistics
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

MiB = 1024 * 1024
DEFAULT_THREADS = "1,2,4,8,12,16,24,32"
IN_PROCESS_APIS = ("py-analyze", "py-reading", "procs", "batch", "iter", "reading", "accent", "g2p")
ALL_APIS = (*IN_PROCESS_APIS, "preprocess")
API_LABELS = {
    "py-analyze": "`analyze()` × N Python threads",
    "py-reading": "`reading()` × N Python threads",
    "procs": "`analyze()` × N processes",
    "batch": "`analyze_batch(num_threads=N)`",
    "iter": "`analyze_iter(num_threads=N)`",
    "reading": "`reading_batch(num_threads=N)`",
    "accent": "`accent_batch(num_threads=N)`",
    "g2p": "`g2p_batch(num_threads=N)`",
    "preprocess": "`pymecari preprocess --fields pron,accent -t N`",
}
CHUNK = 8


# --------------------------------------------------------------------------- helpers


def _read_corpus(path: Path, limit: int | None) -> list[str]:
    with open(path, encoding="utf-8", newline="\n") as f:
        lines = f.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[:limit] if limit else lines


def _cpu_s() -> float:
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return ru.ru_utime + ru.ru_stime


def _maxrss_bytes(ru: Any) -> int:
    return int(ru.ru_maxrss) * (1 if sys.platform == "darwin" else 1024)


def gil_info() -> dict[str, Any]:
    is_enabled = getattr(sys, "_is_gil_enabled", None)
    return {
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "free_threaded_build": bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
        "gil_enabled": bool(is_enabled()) if is_enabled is not None else True,
    }


# --------------------------------------------------------------------------- child: in-process APIs


def _py_threads_runner(fn: Any, texts: list[str], n: int) -> Any:
    """N persistent Python threads; ``run()`` processes ``texts`` once, returns wall seconds."""
    n_chunks = -(-len(texts) // CHUNK)
    start = threading.Barrier(n + 1)
    end = threading.Barrier(n + 1)
    state: dict[str, Any] = {"q": None, "stop": False}
    errors: list[BaseException] = []

    def worker() -> None:
        while True:
            start.wait()
            if state["stop"]:
                return
            q = state["q"]
            try:
                while True:
                    try:
                        i = q.get_nowait()
                    except queue.Empty:
                        break
                    for t in texts[i * CHUNK : (i + 1) * CHUNK]:
                        fn(t)
            except BaseException as exc:  # noqa: BLE001 - reported by the parent
                errors.append(exc)
            end.wait()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(n)]
    for th in threads:
        th.start()

    def run() -> float:
        q: queue.SimpleQueue[int] = queue.SimpleQueue()
        for i in range(n_chunks):
            q.put(i)
        state["q"] = q
        t0 = time.perf_counter()
        start.wait()
        end.wait()
        wall = time.perf_counter() - t0
        if errors:
            raise errors[0]
        return wall

    def stop() -> None:
        state["stop"] = True
        start.wait()
        for th in threads:
            th.join()

    return run, stop


def _procs_worker(model: str, texts: list[str], conn: Any, barrier: Any, reps: int, warm: int) -> None:
    from pymecari import Analyzer

    a = Analyzer(model, offline=True)
    for t in texts[:warm]:
        a.analyze(t)
    cpus = []
    for _ in range(reps):
        barrier.wait()
        c0 = _cpu_s()
        for t in texts:
            a.analyze(t)
        cpus.append(_cpu_s() - c0)
        barrier.wait()
    a.close()
    conn.send({"cpu_s": cpus, "maxrss": _maxrss_bytes(resource.getrusage(resource.RUSAGE_SELF))})
    conn.close()


def _child_procs(args: argparse.Namespace, texts: list[str]) -> dict[str, Any]:
    import multiprocessing as mp

    n = args.threads
    ctx = mp.get_context("spawn")
    reps = args.reps  # fixed: the workers need it up front
    barrier = ctx.Barrier(n + 1)
    pipes, procs = [], []
    for i in range(n):
        share = texts[i::n]
        r, w = ctx.Pipe(duplex=False)
        p = ctx.Process(
            target=_procs_worker,
            args=(args.model, share, w, barrier, reps + 1, max(1, len(share) // 4)),
        )
        p.start()
        pipes.append(r)
        procs.append(p)
    walls = []
    for k in range(reps + 1):  # the first repetition is a warm-up
        barrier.wait()
        t0 = time.perf_counter()
        barrier.wait()
        if k:
            walls.append(time.perf_counter() - t0)
    reports = [r.recv() for r in pipes]
    for p in procs:
        p.join()
    cpu = [sum(rep["cpu_s"][k] for rep in reports) for k in range(1, reps + 1)]
    return {
        "wall_s": walls,
        "cpu_s": cpu,
        "maxrss_total": sum(rep["maxrss"] for rep in reports),
        "maxrss_max": max(rep["maxrss"] for rep in reports),
    }


def child(args: argparse.Namespace) -> dict[str, Any]:
    texts = _read_corpus(args.corpus, args.limit)
    res: dict[str, Any] = {"api": args.api, "threads": args.threads, **gil_info()}
    res["rss_start"] = C.current_rss_bytes()
    if args.api == "procs":
        res.update(_child_procs(args, texts))
        res["gil_enabled_after"] = gil_info()["gil_enabled"]
        return res

    from pymecari import Analyzer

    t0 = time.perf_counter()
    a = Analyzer(args.model, offline=True)
    res["init_s"] = time.perf_counter() - t0
    res["rss_after_init"] = C.current_rss_bytes()
    a.analyze_batch(texts)  # global warm-up (native lookup tables, allocator)
    n = args.threads
    stop = None
    if args.api in ("py-analyze", "py-reading"):
        fn = a.analyze if args.api == "py-analyze" else a.reading
        run_full, stop = _py_threads_runner(fn, texts, n)
        warm_runner, warm_stop = _py_threads_runner(fn, texts[: len(texts) // 4], n)
        warm_runner()
        warm_stop()
    else:
        api = args.api

        def call(items: list[str]) -> Any:
            if api == "batch":
                return a.analyze_batch(items, num_threads=n)
            if api == "iter":
                return list(a.analyze_iter(items, num_threads=n))
            if api == "reading":
                return a.reading_batch(items, num_threads=n)
            if api == "accent":
                return a.accent_batch(items, num_threads=n)
            if api == "g2p":
                return a.g2p_batch(items, num_threads=n)
            raise ValueError(api)

        def run_full() -> float:
            w0 = time.perf_counter()
            out = call(texts)
            wall = time.perf_counter() - w0
            if len(out) != len(texts):
                raise RuntimeError("wrong number of results")
            return wall

        call(texts[: len(texts) // 4])  # warm-up repetition

    walls: list[float] = []
    cpus: list[float] = []
    total = 0.0
    while len(walls) < args.reps or (total < args.min_time and len(walls) < args.max_reps):
        c0 = _cpu_s()
        w = run_full()
        cpus.append(_cpu_s() - c0)
        walls.append(w)
        total += w
    if stop is not None:
        stop()
    res["wall_s"] = walls
    res["cpu_s"] = cpus
    res["rss_end"] = C.current_rss_bytes()
    a.close()
    res["maxrss_total"] = res["maxrss_max"] = _maxrss_bytes(resource.getrusage(resource.RUSAGE_SELF))
    res["gil_enabled_after"] = gil_info()["gil_enabled"]
    return res


# --------------------------------------------------------------------------- orchestrator


def _spawn(cmd: list[str], env: dict[str, str], stdout: Any) -> tuple[float, Any, int, str]:
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, env=env, stdout=stdout, stderr=subprocess.PIPE)
    _, status, ru = os.wait4(p.pid, 0)
    wall = time.perf_counter() - t0
    p.returncode = os.waitstatus_to_exitcode(status)
    err = p.stderr.read().decode("utf-8", "replace") if p.stderr else ""
    if p.stderr:
        p.stderr.close()
    return wall, ru, p.returncode, err


def _run_in_process(py: str, api: str, threads: int, args: argparse.Namespace, env: dict[str, str]) -> dict[str, Any]:
    with tempfile.TemporaryFile() as out:
        cmd = [py, str(Path(__file__).resolve()), "child", "--api", api, "--threads", str(threads),
               "--corpus", str(args.corpus), "--model", args.model, "--reps", str(args.reps),
               "--min-time", str(args.min_time), "--max-reps", str(args.max_reps)]
        if args.limit:
            cmd += ["--limit", str(args.limit)]
        _, _, code, err = _spawn(cmd, env, out)
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    if code != 0:
        raise RuntimeError(f"{py} {api} t={threads} failed ({code}):\n{err[-3000:]}")
    return json.loads(text.strip().splitlines()[-1])


def _run_preprocess(py: str, threads: int, args: argparse.Namespace, env: dict[str, str], corpus: Path,
                    workdir: Path) -> dict[str, Any]:
    walls, cpus, rss = [], [], []
    out = workdir / "out.jsonl"
    for _ in range(args.reps):
        cmd = [py, "-m", "pymecari", "preprocess", str(corpus), "-o", str(out), "--fields", "pron,accent",
               "-t", str(threads), "--overwrite", "--offline", "-m", args.model]
        wall, ru, code, err = _spawn(cmd, env, subprocess.DEVNULL)
        if code != 0:
            raise RuntimeError(f"{py} preprocess t={threads} failed ({code}):\n{err[-3000:]}")
        walls.append(wall)
        cpus.append(ru.ru_utime + ru.ru_stime)
        rss.append(_maxrss_bytes(ru))
    probe = subprocess.run([py, "-c", "import json,sys,sysconfig;g=getattr(sys,'_is_gil_enabled',None);"
                            "import pymecari;print(json.dumps({'python':sys.version.split()[0],"
                            "'free_threaded_build':bool(sysconfig.get_config_var('Py_GIL_DISABLED')),"
                            "'gil_enabled':bool(g()) if g else True}))"],
                           env=env, capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout.strip().splitlines()[-1])
    return {"api": "preprocess", "threads": threads, **info, "wall_s": walls, "cpu_s": cpus,
            "maxrss_total": max(rss), "maxrss_max": max(rss)}


def _summary(r: dict[str, Any], n_texts: int, n_chars: int) -> dict[str, Any]:
    walls, cpus = r["wall_s"], r["cpu_s"]
    tps = [n_texts / w for w in walls]
    med_wall = statistics.median(walls)
    return {
        "reps": len(walls),
        "texts_per_s": statistics.median(tps),
        "texts_per_s_min": min(tps),
        "texts_per_s_max": max(tps),
        "chars_per_s": n_chars / med_wall,
        "cpu_s": statistics.median(cpus),
        "cores_busy": statistics.median(c / w for c, w in zip(cpus, walls)),
        "peak_rss_mib": r["maxrss_total"] / MiB,
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    pythons = [p for p in args.python.split(",") if p]
    apis = [a for a in args.apis.split(",") if a]
    threads = [int(t) for t in args.threads.split(",") if t]
    texts = _read_corpus(args.corpus, args.limit)
    n_texts, n_chars = len(texts), sum(len(t) for t in texts)
    body = "".join(t + "\n" for t in texts).encode("utf-8")
    env = dict(os.environ)
    env.setdefault("PYMECARI_OFFLINE", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    workdir = Path(tempfile.mkdtemp(prefix="bench-ft-"))
    corpus_file = workdir / "corpus.txt"
    corpus_file.write_bytes(body)
    result: dict[str, Any] = {
        "env": C.environment_info(),
        "corpus": str(args.corpus),
        "limit": args.limit,
        "texts": n_texts,
        "chars": n_chars,
        "corpus_sha256": hashlib.sha256(body).hexdigest(),
        "model": args.model,
        "pythons": pythons,
        "rounds": args.rounds,
        "reps": args.reps,
        "min_time": args.min_time,
        "runs": [],
    }
    t_start = time.time()
    for api in apis:
        for nt in threads:
            for rnd in range(args.rounds):
                order = pythons if rnd % 2 == 0 else list(reversed(pythons))
                for py in order:
                    load = os.getloadavg()
                    t0 = time.time()
                    if api == "preprocess":
                        r = _run_preprocess(py, nt, args, env, corpus_file, workdir)
                    else:
                        r = _run_in_process(py, api, nt, args, env)
                    r.update({"python_cmd": py, "round": rnd, "loadavg_before": load,
                              "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0))})
                    r["summary"] = _summary(r, n_texts, n_chars)
                    result["runs"].append(r)
                    s = r["summary"]
                    print(f"[{time.time() - t_start:7.0f}s] {api:10s} t={nt:2d} {py:12s} r{rnd} "
                          f"{s['texts_per_s']:8.1f} texts/s  cores {s['cores_busy']:5.2f}  "
                          f"rss {s['peak_rss_mib']:7.1f} MiB  load {load[0]:.2f}", flush=True)
    result["elapsed_s"] = time.time() - t_start
    for f in workdir.iterdir():
        f.unlink()
    workdir.rmdir()
    return result


# --------------------------------------------------------------------------- report


def _aggregate(runs: list[dict[str, Any]], n_texts: int, n_chars: int) -> dict[str, Any]:
    """Pool the repetitions of every process of one (python, api, threads)."""
    walls = [w for r in runs for w in r["wall_s"]]
    cpus = [c for r in runs for c in r["cpu_s"]]
    tps = sorted(n_texts / w for w in walls)
    return {
        "python": runs[0]["python"],
        "gil": runs[0].get("gil_enabled_after", runs[0]["gil_enabled"]),
        "n": len(walls),
        "tps": statistics.median(tps),
        "tps_lo": tps[0],
        "tps_hi": tps[-1],
        "cps": n_chars / statistics.median(walls),
        "cores": statistics.median(c / w for c, w in zip(cpus, walls)),
        "rss": statistics.median(r["maxrss_total"] for r in runs) / MiB,
        "load": max(r["loadavg_before"][0] for r in runs),
    }


def _label(agg: dict[str, Any]) -> str:
    return f"{agg['python']}{'' if agg['gil'] else ' (no GIL)'}"


def markdown(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for res in results:
        env = res["env"]
        lines.append(f"### {' vs '.join(res['pythons'])}")
        lines.append("")
        lines.append(f"- {env['cpu']} ({env['cpu_count_logical']} logical CPUs), {env['platform']}; "
                     f"model `{res['model']}`; {res['texts']} texts / {res['chars']} chars "
                     f"(`{Path(res['corpus']).name}` first {res['limit']}, sha256 `{res['corpus_sha256'][:12]}…`); "
                     f"{res['rounds']} rounds × ≥{res['reps']} reps; elapsed {res['elapsed_s'] / 60:.1f} min.")
        lines.append("- texts/s = median of all repetitions [min–max]; cores = CPU time / wall; RSS = peak (MiB).")
        lines.append("")
        groups: dict[tuple[str, int, str], list[dict[str, Any]]] = {}
        for r in res["runs"]:
            groups.setdefault((r["api"], r["threads"], r["python_cmd"]), []).append(r)
        apis = list(dict.fromkeys(r["api"] for r in res["runs"]))
        pys = res["pythons"]
        for api in apis:
            ths = sorted({r["threads"] for r in res["runs"] if r["api"] == api})
            aggs = {(t, py): _aggregate(groups[(api, t, py)], res["texts"], res["chars"])
                    for t in ths for py in pys if (api, t, py) in groups}
            if not aggs:
                continue
            first = {py: next(v for (t, p), v in aggs.items() if p == py) for py in pys}
            lines.append(f"#### {API_LABELS.get(api, api)}")
            lines.append("")
            head = ["N"]
            for py in pys:
                lab = _label(first[py])
                head += [f"{lab} texts/s", "cores", "RSS"]
            if len(pys) == 2:
                head.append("ratio")
            rows = []
            for t in ths:
                row: list[Any] = [t]
                for py in pys:
                    a = aggs.get((t, py))
                    if a is None:
                        row += ["-", "-", "-"]
                        continue
                    row += [f"{a['tps']:,.0f} [{a['tps_lo']:,.0f}–{a['tps_hi']:,.0f}]",
                            f"{a['cores']:.2f}", f"{a['rss']:.0f}"]
                if len(pys) == 2 and (t, pys[0]) in aggs and (t, pys[1]) in aggs:
                    row.append(f"{aggs[(t, pys[1])]['tps'] / aggs[(t, pys[0])]['tps']:.2f}")
                rows.append(row)
            lines.append(C.md_table(head, rows))
            lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- micro


def micro(args: argparse.Namespace) -> dict[str, Any]:
    from pymecari import Analyzer, _native
    from pymecari._convert import build_result_compact

    texts = _read_corpus(args.corpus, args.limit)
    a = Analyzer(args.model, offline=True)
    a.analyze_batch(texts)
    info = a.model_info
    engine = a._engine
    lib = _native.load_library()
    raws = [engine.analyze_raw(t, _native.OUTPUT_COMPACT_JSON) for t in texts]
    decoded = [json.loads(r) for r in raws]
    threads = [int(t) for t in args.threads.split(",")]
    out: dict[str, Any] = {**gil_info(), "texts": len(texts), "raw_bytes_mean": statistics.fmean(map(len, raws)),
                           "tests": {}}

    def scale(name: str, body: Any, total_items: int) -> None:
        """``total_items`` calls split over N threads (fixed total work)."""
        rows = []
        for n in threads:
            per_thread_items = max(1, total_items // n)
            start = threading.Barrier(n + 1)
            done = threading.Barrier(n + 1)

            def worker(idx: int) -> None:
                start.wait()
                body(idx, per_thread_items)
                done.wait()

            vals = []
            for _ in range(args.reps):
                ths = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
                for th in ths:
                    th.start()
                c0 = _cpu_s()
                t0 = time.perf_counter()
                start.wait()
                done.wait()
                wall = time.perf_counter() - t0
                cpu = _cpu_s() - c0
                for th in ths:
                    th.join()
                vals.append((n * per_thread_items / wall, cpu / wall))
            rows.append({"threads": n, "ops_per_s": statistics.median(v[0] for v in vals),
                         "cores": statistics.median(v[1] for v in vals)})
            print(f"{name:22s} t={n:2d} {rows[-1]['ops_per_s']:12,.0f} ops/s  cores {rows[-1]['cores']:.2f}",
                  flush=True)
        out["tests"][name] = rows

    import ctypes

    abi = lib.mecari_capi_abi_version
    # The same function through a PYFUNCTYPE prototype: called without releasing the GIL.
    abi_keep_gil = ctypes.PYFUNCTYPE(ctypes.c_uint32)(ctypes.cast(abi, ctypes.c_void_p).value)

    def ctypes_noop(_i: int, k: int) -> None:
        for _ in range(k):
            abi()

    def ctypes_noop_keep_gil(_i: int, k: int) -> None:
        for _ in range(k):
            abi_keep_gil()

    def empty_analyze(_i: int, k: int) -> None:
        f = engine.analyze_raw
        fmt = _native.OUTPUT_PRON
        for _ in range(k):
            f("", fmt)

    m = len(raws)

    def decode(i: int, k: int) -> None:
        for j in range(k):
            json.loads(raws[(i * 7919 + j) % m])

    def build(i: int, k: int) -> None:
        for j in range(k):
            x = (i * 7919 + j) % m
            build_result_compact(decoded[x], texts[x], info)

    def decode_build(i: int, k: int) -> None:
        for j in range(k):
            x = (i * 7919 + j) % m
            build_result_compact(json.loads(raws[x]), texts[x], info)

    scale("ctypes_noop_call", ctypes_noop, args.ops)
    scale("ctypes_noop_keep_gil", ctypes_noop_keep_gil, args.ops)
    scale("analyze_raw_empty", empty_analyze, args.ops // 4)
    scale("json_decode", decode, args.ops // 8)
    scale("build_result", build, args.ops // 16)
    scale("decode_and_build", decode_build, args.ops // 16)

    # Memory per result: RSS growth while holding the results of the corpus.
    import gc

    gc.collect()
    r0 = C.current_rss_bytes() or 0
    held = [build_result_compact(json.loads(r), t, info) for r, t in zip(raws, texts)]
    gc.collect()
    r1 = C.current_rss_bytes() or 0
    out["rss_per_result_bytes"] = (r1 - r0) / len(held)
    try:
        import tracemalloc

        del held
        gc.collect()
        tracemalloc.start()
        s0 = tracemalloc.get_traced_memory()[0]
        held = [build_result_compact(json.loads(r), t, info) for r, t in zip(raws, texts)]
        s1 = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        out["traced_per_result_bytes"] = (s1 - s0) / len(held)
    except Exception as exc:  # noqa: BLE001
        out["traced_per_result_bytes"] = None
        out["traced_error"] = repr(exc)
    del held
    print(f"rss/result {out['rss_per_result_bytes']:.0f} B  traced/result {out['traced_per_result_bytes']}")
    a.close()
    out["gil_enabled_after"] = gil_info()["gil_enabled"]
    return out


# --------------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--corpus", type=Path, required=True)
        p.add_argument("--limit", type=int, default=2000)
        p.add_argument("--model", default="prons_pitch")
        p.add_argument("--reps", type=int, default=2)

    p = sub.add_parser("run")
    common(p)
    p.add_argument("--python", default=sys.executable, help="interpreters, comma-separated (A,B)")
    p.add_argument("--apis", default=",".join(ALL_APIS))
    p.add_argument("--threads", default=DEFAULT_THREADS)
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--min-time", type=float, default=1.0)
    p.add_argument("--max-reps", type=int, default=8)
    p.add_argument("--out-json", type=Path, required=True)
    p.add_argument("--out-md", type=Path, default=None)

    p = sub.add_parser("child")
    common(p)
    p.add_argument("--api", choices=IN_PROCESS_APIS, required=True)
    p.add_argument("--threads", type=int, required=True)
    p.add_argument("--min-time", type=float, default=1.0)
    p.add_argument("--max-reps", type=int, default=8)

    p = sub.add_parser("micro")
    common(p)
    p.add_argument("--threads", default="1,2,4,8,12,24")
    p.add_argument("--ops", type=int, default=100_000, help="ctypes calls per test (others: fewer)")
    p.add_argument("--out-json", type=Path, required=True)

    p = sub.add_parser("report")
    p.add_argument("inputs", type=Path, nargs="+")
    p.add_argument("--out-md", type=Path, required=True)

    args = ap.parse_args()
    if args.cmd == "child":
        print(json.dumps(child(args)))
    elif args.cmd == "run":
        res = run(args)
        C.write_json(args.out_json, res)
        if args.out_md:
            args.out_md.write_text(markdown([res]) + "\n", encoding="utf-8")
    elif args.cmd == "micro":
        res = micro(args)
        res["env"] = C.environment_info()
        C.write_json(args.out_json, res)
    else:
        results = [json.loads(p.read_text(encoding="utf-8")) for p in args.inputs]
        args.out_md.write_text(markdown(results) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
