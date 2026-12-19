"""Same-machine comparison of pymecari versions, the official Mecari CLI and OpenJTalk.

Every system is measured in a fresh process per round, and the order of the systems
rotates from round to round (A B C, B C A, C A B, ...), so drift of the machine
(turbo, temperature, other load) spreads over all of them. Medians and ranges over
the rounds are reported.

    python benchmarks/compare_versions.py \\
      --pymecari 0.1.0=/venvs/010/bin/python --pymecari 0.2.0=/venvs/020/bin/python \\
      --pymecari dev=/venvs/dev/bin/python \\
      --cli build/bin/mecari_analyze_main --openjtalk pyopenjtalk,pyopenjtalk-plus \\
      --corpus benchmarks/data/generated/synth-10000.txt --out benchmarks/results/versions

Measured per pymecari system and model (``prons`` and ``prons_pitch``):

- ``init``: ``Analyzer(model)`` with the model already cached (warm), first call, RSS.
- ``cold_init`` (``--cold``): the same with a cache that holds only the downloaded
  ``.bin.xz`` (decompression, checksum and, from 0.2.0, writing the uncompressed
  ``.bin`` for mmap). ``--download`` also times the download into an empty cache
  (network-bound; one run).
- ``single``: per-sentence latency of ``analyze()`` (full result) and of
  ``reading()`` (pronunciation only), p50 / p95 / p99, on the self-made sentences
  of ``_common.perf_corpus()``.
- ``batch``: sentences/s, characters/s and CPU utilisation (process CPU time / wall
  time) of ``analyze_batch()`` and of ``reading_batch()`` (or ``analyze_batch`` +
  ``.pron`` in versions without it) on ``--corpus`` for each ``--threads`` value.
- ``peak_rss``: peak RSS of the process after everything above.

The official CLI (``mecari_analyze_main``) is timed on the whole corpus in one
process (model load included) and on one line (model load only); the difference is
its analysis time. It runs on its own thread pool (no thread option): its CPU
utilisation (CPU time / wall time) is reported next to it. OpenJTalk systems (in their
own venvs) are timed per sentence for ``g2p(kana=True)`` and ``extract_fullcontext``
— different outputs than Mecari's, so they are reported in separate tables, never as
one ranking.

Results: ``compare_versions.json`` and ``compare_versions.md`` in ``--out``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C

MODELS = ("prons", "prons_pitch")

# Runs inside a pymecari venv. argv[1]: path of a JSON config file. Prints one JSON line.
_PYMECARI = r"""
import json, os, resource, sys, time
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
def rss():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
def peak():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r * 1024 if sys.platform != "darwin" else r
def pct(xs, q):
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo = int(k); hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)
t0 = time.perf_counter()
import pymecari
import_s = time.perf_counter() - t0
from pymecari import models as _m
out = {"version": pymecari.__version__, "release": _m.MODEL_RELEASE, "import_s": import_s,
       "rss_start": rss()}
t0 = time.perf_counter()
a = pymecari.Analyzer(cfg["model"])
out["init_s"] = time.perf_counter() - t0
out["rss_after_init"] = rss()
t0 = time.perf_counter()
a.analyze("最初の文です。")
out["first_call_s"] = time.perf_counter() - t0
if cfg.get("init_only"):
    print(json.dumps(out)); sys.exit(0)
single = cfg["single"]
for t in single[:50]:
    a.analyze(t); a.reading(t)
res = {}
for name, fn in (("analyze", a.analyze), ("reading", a.reading)):
    times = []
    for _ in range(cfg["repeat"]):
        for t in single:
            s = time.perf_counter(); fn(t); times.append(time.perf_counter() - s)
    res[name] = {"p50_ms": 1e3 * pct(times, 0.5), "p95_ms": 1e3 * pct(times, 0.95),
                 "p99_ms": 1e3 * pct(times, 0.99), "mean_ms": 1e3 * sum(times) / len(times),
                 "n": len(times)}
out["single"] = res
corpus = cfg["corpus"]
chars = sum(len(t) for t in corpus)
if hasattr(a, "reading_batch"):
    rb = lambda xs, n: a.reading_batch(xs, num_threads=n)
    out["reading_batch_api"] = "reading_batch"
else:
    rb = lambda xs, n: [r.pron for r in a.analyze_batch(xs, num_threads=n)]
    out["reading_batch_api"] = "analyze_batch"
batch = {}
for n in cfg["threads"]:
    a.analyze_batch(corpus[:64], num_threads=n)
    row = {}
    for name, fn in (("analyze_batch", lambda xs: a.analyze_batch(xs, num_threads=n)),
                     ("reading_batch", lambda xs: rb(xs, n))):
        w = time.perf_counter(); c = time.process_time()
        r = fn(corpus)
        wall = time.perf_counter() - w; cpu = time.process_time() - c
        assert len(r) == len(corpus)
        row[name] = {"wall_s": wall, "sentences_per_s": len(corpus) / wall,
                     "chars_per_s": chars / wall, "cpu_util": cpu / wall}
    batch[str(n)] = row
out["batch"] = batch
out["peak_rss"] = peak()
a.close()
print(json.dumps(out))
"""

# Runs inside an OpenJTalk venv (pyopenjtalk or pyopenjtalk-plus).
_OPENJTALK = r"""
import json, resource, sys, time
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
def pct(xs, q):
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo = int(k); hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)
t0 = time.perf_counter()
import pyopenjtalk
pyopenjtalk.g2p("最初の文です。", kana=True)
out = {"init_s": time.perf_counter() - t0}
single = cfg["single"]
res = {}
for name, fn in (("g2p_kana", lambda t: pyopenjtalk.g2p(t, kana=True)),
                 ("extract_fullcontext", pyopenjtalk.extract_fullcontext)):
    for t in single[:50]:
        fn(t)
    times = []
    for _ in range(cfg["repeat"]):
        for t in single:
            s = time.perf_counter(); fn(t); times.append(time.perf_counter() - s)
    res[name] = {"p50_ms": 1e3 * pct(times, 0.5), "p95_ms": 1e3 * pct(times, 0.95),
                 "p99_ms": 1e3 * pct(times, 0.99), "mean_ms": 1e3 * sum(times) / len(times),
                 "n": len(times)}
corpus = cfg["corpus"]
w = time.perf_counter(); c = time.process_time()
for t in corpus:
    pyopenjtalk.g2p(t, kana=True)
wall = time.perf_counter() - w
res["g2p_kana_corpus"] = {"sentences_per_s": len(corpus) / wall,
                          "chars_per_s": sum(map(len, corpus)) / wall,
                          "cpu_util": (time.process_time() - c) / wall}
out["single"] = res
r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
out["peak_rss"] = r * (1024 if sys.platform != "darwin" else 1)
print(json.dumps(out))
"""


def _run(
    py: str, code: str, cfg: dict[str, Any], env: dict[str, str] | None = None
) -> dict[str, Any]:
    e = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYMECARI_NATIVE_LIB")}
    e.update(env or {})
    # The config (with the corpus) goes through a file: too long for a command line.
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as f:
        json.dump(cfg, f, ensure_ascii=False)
    try:
        p = subprocess.run(  # noqa: PLW1510
            [py, "-I", "-c", code, f.name],
            capture_output=True,
            text=True,
            env=e,
            cwd=tempfile.gettempdir(),
        )
    finally:
        os.unlink(f.name)
    if p.returncode != 0:
        raise SystemExit(f"compare_versions: {py} failed:\n{p.stderr[-3000:]}")
    result: dict[str, Any] = json.loads(p.stdout.strip().splitlines()[-1])
    return result


def _cold_cache(src_cache: Path, release_dir_name: str, model: str, dst: Path) -> None:
    """A cache dir holding only the downloaded .bin.xz of ``model`` (as after a download)."""
    if dst.exists():
        shutil.rmtree(dst)
    d = dst / "models" / release_dir_name
    d.mkdir(parents=True)
    shutil.copy2(src_cache / "models" / release_dir_name / f"mecari_{model}.bin.xz", d)


def _release_of(py: str) -> str:
    out = subprocess.run(  # noqa: PLW1510
        [py, "-I", "-c", "from pymecari import models; print(models.MODEL_RELEASE)"],
        capture_output=True,
        text=True,
        cwd=tempfile.gettempdir(),
    )
    return out.stdout.strip()


def _time_cli(cli: str, model_file: Path, corpus_file: Path, work: Path) -> tuple[float, float]:
    """Wall time and CPU time (user + system, all of its threads) of one CLI run."""
    env = dict(os.environ)
    rf = Path(f"{cli}.runfiles")
    if rf.is_dir():
        env.setdefault("RUNFILES_DIR", str(rf.resolve()))
    mf = Path(f"{cli}.runfiles_manifest")
    if mf.is_file():
        env.setdefault("RUNFILES_MANIFEST_FILE", str(mf.resolve()))
    cmd = [
        cli,
        f"--model={model_file}",
        f"--input={corpus_file}",
        "--input_format=plain",
        f"--output={work / 'cli.out'}",
        "--output_format=mcorpus",
    ]
    import resource  # noqa: PLC0415 - POSIX only, like the CLI benchmark itself

    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True, capture_output=True, env=env)
    wall = time.perf_counter() - t0
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
    return wall, cpu


def _median(xs: list[float]) -> dict[str, float]:
    return {"median": statistics.median(xs), "min": min(xs), "max": max(xs)}


def main() -> int:  # noqa: PLR0912, PLR0915
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pymecari", action="append", default=[], metavar="NAME=PYTHON")
    ap.add_argument("--cli", help="official mecari_analyze_main binary")
    ap.add_argument("--cli-models", help="dir with the .bin.xz files for the CLI (default: cache)")
    ap.add_argument("--openjtalk", default="", help="comma list: pyopenjtalk,pyopenjtalk-plus")
    ap.add_argument("--venv-base", type=Path, default=C.DEFAULT_VENV_BASE)
    ap.add_argument("--corpus", type=Path, required=True, help="text file, one sentence per line")
    ap.add_argument("--corpus-lines", type=int, default=10_000)
    ap.add_argument("--threads", default="1,2,4,8,12,16,24,32")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--repeat", type=int, default=3, help="passes over the single-sentence corpus")
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--cold", action="store_true", help="also time init from a .bin.xz-only cache")
    ap.add_argument("--download", action="store_true", help="also time one download (network)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    corpus = [t for t in args.corpus.read_text(encoding="utf-8").splitlines() if t][
        : args.corpus_lines
    ]
    single = C.perf_corpus()
    threads = [int(x) for x in args.threads.split(",") if x]
    models = args.models.split(",")
    systems = dict(s.split("=", 1) for s in args.pymecari)
    cache = Path(os.environ.get("PYMECARI_CACHE_DIR", str(Path.home() / ".cache" / "pymecari")))
    work = Path(tempfile.mkdtemp(prefix="compare-versions-"))
    report: dict[str, Any] = {
        "environment": C.environment_info(),
        "settings": {
            "corpus": str(args.corpus),
            "corpus_lines": len(corpus),
            "corpus_chars": sum(map(len, corpus)),
            "single_sentences": len(single),
            "threads": threads,
            "rounds": args.rounds,
            "repeat": args.repeat,
        },
        "pymecari": {},
        "cli": {},
        "openjtalk": {},
    }
    base_cfg = {"corpus": corpus, "single": single, "threads": threads, "repeat": args.repeat}

    names = list(systems)
    for model in models:
        runs: dict[str, list[dict[str, Any]]] = {n: [] for n in names}
        for r in range(args.rounds):
            order = names[r % len(names) :] + names[: r % len(names)]
            for n in order:
                res = _run(
                    systems[n], _PYMECARI, {**base_cfg, "model": model}, {"PYMECARI_OFFLINE": "1"}
                )
                runs[n].append(res)
                print(
                    f"[compare_versions] {model} round {r + 1} {n}: init {res['init_s']:.3f} s, "
                    f"analyze p50 {res['single']['analyze']['p50_ms']:.3f} ms",
                    file=sys.stderr,
                    flush=True,
                )
        for n in names:
            report["pymecari"].setdefault(
                n, {"version": runs[n][0]["version"], "release": runs[n][0]["release"]}
            )[model] = {"runs": runs[n]}
        if args.cold:
            for n in names:
                rel = _release_of(systems[n])
                cold = []
                for _ in range(args.rounds):
                    _cold_cache(cache, rel, model, work / "cold")
                    res = _run(
                        systems[n],
                        _PYMECARI,
                        {**base_cfg, "model": model, "init_only": True},
                        {"PYMECARI_OFFLINE": "1", "PYMECARI_CACHE_DIR": str(work / "cold")},
                    )
                    cold.append(res["init_s"])
                report["pymecari"][n][model]["cold_init_s"] = cold
        if args.download:
            for n in names:
                d = work / "dl"
                shutil.rmtree(d, ignore_errors=True)
                code = (
                    "import time,pymecari;t=time.perf_counter();"
                    f"pymecari.download_model({model!r}, progress=False);"
                    "print(time.perf_counter()-t)"
                )
                p = subprocess.run(  # noqa: PLW1510
                    [systems[n], "-I", "-c", code],
                    capture_output=True,
                    text=True,
                    env={**os.environ, "PYMECARI_CACHE_DIR": str(d)},
                    cwd=tempfile.gettempdir(),
                )
                report["pymecari"][n][model]["download_s"] = (
                    float(p.stdout.strip()) if p.returncode == 0 else None
                )

    if args.cli:
        corpus_file = work / "corpus.txt"
        corpus_file.write_text("\n".join(corpus) + "\n", encoding="utf-8")
        one = work / "one.txt"
        one.write_text("最初の文です。\n", encoding="utf-8")
        mdir = Path(args.cli_models) if args.cli_models else None
        for model in models:
            mf = (mdir / f"mecari_{model}.bin.xz") if mdir else None
            if mf is None:
                rel = _release_of(list(systems.values())[-1])  # the newest system's release
                mf = cache / "models" / rel / f"mecari_{model}.bin.xz"
            full, load, cpu_util = [], [], []
            for _ in range(args.rounds):
                load.append(_time_cli(args.cli, mf, one, work)[0])
                wall, cpu = _time_cli(args.cli, mf, corpus_file, work)
                full.append(wall)
                cpu_util.append(cpu / wall)
            analysis = [f - lo for f, lo in zip(full, load, strict=True)]
            report["cli"][model] = {
                "model_file": str(mf),
                "load_s": load,
                "corpus_s": full,
                "cpu_util": cpu_util,
                "sentences_per_s": [len(corpus) / a for a in analysis],
            }

    for name in [x for x in args.openjtalk.split(",") if x]:
        py = str(C.ensure_ojt_venv(name, args.venv_base))
        report["openjtalk"][name] = {
            "runs": [_run(py, _OPENJTALK, base_cfg) for _ in range(args.rounds)]
        }

    args.out.mkdir(parents=True, exist_ok=True)
    C.write_json(args.out / "compare_versions.json", report)
    md = to_markdown(report)
    (args.out / "compare_versions.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def _fmt(xs: list[float], digits: int = 3) -> str:
    m = _median(xs)
    return f"{m['median']:.{digits}f} ({m['min']:.{digits}f}–{m['max']:.{digits}f})"


def _med(runs: list[dict[str, Any]], *path: str) -> float:
    vals = []
    for r in runs:
        v: Any = r
        for k in path:
            v = v[k]
        vals.append(float(v))
    return statistics.median(vals)


def _lat(runs: list[dict[str, Any]], key: str) -> str:
    """p50 / p95 / p99 in ms, each the median over the rounds."""
    return " / ".join(f"{_med(runs, 'single', key, q):.3f}" for q in ("p50_ms", "p95_ms", "p99_ms"))


def _mib(runs: list[dict[str, Any]], key: str) -> str:
    return f"{_med(runs, key) / 2**20:.1f}"


def _pymecari_tables(rep: dict[str, Any], model: str) -> list[str]:
    out = [
        f"## {model}",
        "",
        "| system | init s (warm) | init s (cold) | first call s | RSS after init MiB "
        "| analyze p50 / p95 / p99 ms | reading p50 / p95 / p99 ms | peak RSS MiB |",
        "|---|---|---|---|---:|---|---|---:|",
    ]
    rows = [(n, v) for n, v in rep["pymecari"].items() if model in v]
    for name, v in rows:
        runs = v[model]["runs"]
        cold = v[model].get("cold_init_s")
        out.append(
            f"| {name} ({v['version']}, {v['release']}) | {_fmt([r['init_s'] for r in runs])} "
            f"| {_fmt(cold) if cold else '—'} | {_fmt([r['first_call_s'] for r in runs], 4)} "
            f"| {_mib(runs, 'rss_after_init')} | {_lat(runs, 'analyze')} | {_lat(runs, 'reading')} "
            f"| {_mib(runs, 'peak_rss')} |"
        )
    threads = rep["settings"]["threads"]
    for api in ("analyze_batch", "reading_batch"):
        out += [
            "",
            f"{model}, `{api}` sentences/s (median of rounds; CPU utilisation in brackets):",
            "",
            "| system | " + " | ".join(f"{t} thr" for t in threads) + " |",
            "|---|" + "---:|" * len(threads),
        ]
        for name, v in rows:
            runs = v[model]["runs"]
            cells = [
                f"{_med(runs, 'batch', str(t), api, 'sentences_per_s'):,.0f} "
                f"({_med(runs, 'batch', str(t), api, 'cpu_util'):.1f})"
                for t in threads
            ]
            note = "" if api == "analyze_batch" else f" [{runs[0]['reading_batch_api']}]"
            out.append(f"| {name}{note} | " + " | ".join(cells) + " |")
    dl = {n: v[model].get("download_s") for n, v in rows}
    if any(dl.values()):
        out += [
            "",
            "Download (one run, network): "
            + ", ".join(f"{n} {x:.1f} s" for n, x in dl.items() if x),
        ]
    if model in rep["cli"]:
        c = rep["cli"][model]
        out += [
            "",
            f"Official CLI ({model}, `{Path(c['model_file']).parent.name}`, one process, its own "
            f"thread pool, CPU utilisation {_fmt(c.get('cpu_util', [0.0]), 1)}): "
            f"load {_fmt(c['load_s'])} s, "
            f"corpus {_fmt(c['corpus_s'])} s, analysis {_fmt(c['sentences_per_s'], 0)} sentences/s",
        ]
    return [*out, ""]


def to_markdown(rep: dict[str, Any]) -> str:
    s = rep["settings"]
    env = rep["environment"]
    out = [
        "# pymecari versions, official CLI and OpenJTalk on one machine",
        "",
        f"Environment: {env.get('cpu')}, {env.get('platform')}, Python {env.get('python')}. "
        f"Corpus: {s['corpus_lines']} lines ({s['corpus_chars']} characters); single-sentence "
        f"corpus {s['single_sentences']} sentences x {s['repeat']}; {s['rounds']} rounds, "
        "median (min–max).",
        "",
    ]
    models = sorted(
        {m for v in rep["pymecari"].values() for m in v if m not in ("version", "release")}
    )
    for model in models:
        out += _pymecari_tables(rep, model)
    if rep["openjtalk"]:
        out += [
            "## OpenJTalk (different outputs: not a ranking with Mecari)",
            "",
            "| system | init s | g2p(kana) p50 / p95 / p99 ms "
            "| extract_fullcontext p50 / p95 / p99 ms | g2p(kana) sentences/s | peak RSS MiB |",
            "|---|---|---|---|---:|---:|",
        ]
        for name, v in rep["openjtalk"].items():
            runs = v["runs"]
            sps = _med(runs, "single", "g2p_kana_corpus", "sentences_per_s")
            out.append(
                f"| {name} | {_fmt([r['init_s'] for r in runs])} | {_lat(runs, 'g2p_kana')} "
                f"| {_lat(runs, 'extract_fullcontext')} | {sps:,.0f} | {_mib(runs, 'peak_rss')} |"
            )
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.exit(main())
