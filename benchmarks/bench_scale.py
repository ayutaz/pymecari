"""Large-scale throughput / memory benchmark (one configuration per process).

Streams a text file (one text per line) through pymecari and records:

  * texts/s, chars/s, wall time
  * CPU utilisation (process user+sys CPU time / wall / logical CPUs)
  * RSS sampled every --sample-interval seconds: before init, after init,
    steady state (median of the samples in the second half of the run),
    max sampled, peak (OS high-water mark), and the RSS slope over the second
    half (MiB per million texts; ~0 means no growth)
  * thread count (max sampled)

Two I/O modes, so inference-only and end-to-end numbers stay separate:

  --io none     read the whole input first (not timed), then time inference
                only; results are dropped
  --io stream   read lines lazily and write one JSON line per text
                (pron + accent phrases) to --output; everything is timed

--api batch      ``Analyzer.analyze_batch(chunk, num_threads=T)`` per --chunk texts
--api analyze    with T=1, ``analyze`` in a loop
--api reading    ``Analyzer.reading_batch(chunk, num_threads=T)`` per chunk
--api iter       one ``Analyzer.analyze_iter(stream, batch_size=--chunk)`` over the input
--api iter-pron  the same with ``output="pron"``
(reading / iter* need a pymecari with those APIs). Requires psutil.

  PYTHONPATH=src python benchmarks/bench_scale.py --input synth-100000.txt \
      --model prons_pitch --threads 8 --chunk 1024 --io none --out r.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import statistics
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

MiB = 1024 * 1024


class Sampler(threading.Thread):
    """Samples RSS and thread count of this process."""

    def __init__(self, interval: float) -> None:
        super().__init__(daemon=True)
        import psutil  # type: ignore[import-not-found]

        self.proc = psutil.Process()
        self.interval = interval
        self.samples: list[tuple[float, int, int, int]] = []  # (t, rss, threads, texts_done)
        self.done = 0
        self._halt = threading.Event()

    def run(self) -> None:
        while not self._halt.is_set():
            mi = self.proc.memory_info()
            self.samples.append((time.perf_counter(), mi.rss, self.proc.num_threads(), self.done))
            self._halt.wait(self.interval)

    def stop(self) -> None:
        self._halt.set()
        self.join()


def _lines(path: Path) -> Iterator[str]:
    with open(path, encoding="utf-8", newline="\n") as f:
        for ln in f:
            yield ln[:-1] if ln.endswith("\n") else ln


def _chunks(it: Iterator[str], n: int) -> Iterator[list[str]]:
    while chunk := list(itertools.islice(it, n)):
        yield chunk


def _record(r: Any) -> str:
    return json.dumps(
        {"pron": r.pron, "accent": [[p.pron, p.accent_type] for p in r.accent_phrases]},
        ensure_ascii=False,
    )


class _Counted:
    """Iterator wrapper that counts the characters it hands out."""

    def __init__(self, it: Iterator[str]) -> None:
        self._it = it
        self.chars = 0

    def __iter__(self) -> _Counted:
        return self

    def __next__(self) -> str:
        t = next(self._it)
        self.chars += len(t)
        return t


def run(args: argparse.Namespace) -> dict[str, Any]:
    import psutil  # type: ignore[import-not-found]

    proc = psutil.Process()
    rss_before = proc.memory_info().rss
    from pymecari import Analyzer, _native

    t0 = time.perf_counter()
    analyzer = Analyzer(args.model, model_path=args.model_path, offline=True)
    init_s = time.perf_counter() - t0
    rss_after_init = proc.memory_info().rss

    if args.io == "none":
        texts: Iterator[str] = iter(list(itertools.islice(_lines(args.input), args.limit)))
    else:
        texts = itertools.islice(_lines(args.input), args.limit)
    out = open(args.output, "w", encoding="utf-8", newline="\n") if args.io == "stream" else None  # noqa: SIM115

    sampler = Sampler(args.sample_interval)
    cpu0 = proc.cpu_times()
    sampler.start()
    w0 = time.perf_counter()
    n = chars = 0
    if args.api in ("iter", "iter-pron"):
        counted = _Counted(texts)
        output = "pron" if args.api == "iter-pron" else "result"
        for r in analyzer.analyze_iter(counted, num_threads=args.threads, batch_size=args.chunk, output=output):
            if out is not None:
                out.write(r if isinstance(r, str) else _record(r))
                out.write("\n")
            n += 1
            if n % 1024 == 0:
                sampler.done = n
        chars = counted.chars
        sampler.done = n
    for chunk in _chunks(texts, args.chunk) if args.api not in ("iter", "iter-pron") else ():
        if args.threads == 1 and args.api == "analyze":
            results: list[Any] = [analyzer.analyze(t) for t in chunk]
        elif args.api == "reading":
            results = analyzer.reading_batch(chunk, num_threads=args.threads)
        else:
            results = analyzer.analyze_batch(chunk, num_threads=args.threads)
        if out is not None:
            out.write("\n".join(r if isinstance(r, str) else _record(r) for r in results))
            out.write("\n")
        n += len(chunk)
        chars += sum(len(t) for t in chunk)
        sampler.done = n
        del results
    wall = time.perf_counter() - w0
    sampler.stop()
    cpu1 = proc.cpu_times()
    if out is not None:
        out.close()
    peak, peak_method = C.peak_rss_bytes()
    analyzer.close()
    rss_after_close = proc.memory_info().rss

    cpu_s = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    s = sampler.samples
    second_half = s[len(s) // 2 :] or s
    steady = statistics.median(x[1] for x in second_half) if second_half else None
    slope = None
    if len(second_half) >= 3 and second_half[-1][3] > second_half[0][3]:
        # Least squares of RSS over texts processed.
        xs = [x[3] for x in second_half]
        ys = [x[1] for x in second_half]
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        den = sum((x - mx) ** 2 for x in xs)
        if den > 0:
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den * 1_000_000 / MiB
    return {
        "model": args.model,
        "input": str(args.input),
        "texts": n,
        "chars": chars,
        "threads": args.threads,
        "chunk": args.chunk,
        "api": args.api,
        "native_batch_api": bool(getattr(analyzer, "_fast", False)),
        "io": args.io,
        "init_s": init_s,
        "wall_s": wall,
        "texts_per_s": n / wall if wall else None,
        "chars_per_s": chars / wall if wall else None,
        "cpu_s": cpu_s,
        "cpu_util_pct_of_machine": 100 * cpu_s / wall / (os.cpu_count() or 1) if wall else None,
        "cpu_cores_busy": cpu_s / wall if wall else None,
        "rss_mib": {
            "before_init": rss_before / MiB,
            "after_init": rss_after_init / MiB,
            "steady": steady / MiB if steady else None,
            "max_sampled": max(x[1] for x in s) / MiB if s else None,
            "peak": peak / MiB if peak else None,
            "after_close": rss_after_close / MiB,
        },
        "peak_method": peak_method,
        "rss_slope_mib_per_million_texts": slope,
        "threads_max_sampled": max(x[2] for x in s) if s else None,
        "samples": len(s),
        "native_build_info": _native.build_info(),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--model-path", default=None)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--chunk", type=int, default=1024)
    ap.add_argument("--api", choices=["analyze", "batch", "reading", "iter", "iter-pron"], default="batch")
    ap.add_argument("--io", choices=["none", "stream"], default="none")
    ap.add_argument("--output", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--sample-interval", type=float, default=0.5)
    ap.add_argument("--out", type=Path, default=None, help="result JSON")
    args = ap.parse_args()
    if args.io == "stream" and args.output is None:
        ap.error("--io stream needs --output")
    res = run(args)
    res["env"] = C.environment_info()
    res["native_lib"] = os.environ.get("PYMECARI_NATIVE_LIB")
    if args.out:
        C.write_json(args.out, res)
    print(json.dumps({k: v for k, v in res.items() if k not in ("env", "native_build_info")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
