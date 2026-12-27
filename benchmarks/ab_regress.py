"""Performance regression check: two pymecari builds, measured alternately on one machine.

Shared CI runners differ in CPU, neighbour load and turbo state from run to run, so
absolute numbers of two runs cannot be compared. This script installs a baseline wheel
and a candidate wheel into two venvs on the same runner and measures them in
alternating rounds (A B, B A, A B, ...). Each round runs a fresh process per build
(model load and warm-up excluded) and records:

- ``single``: seconds for ``Analyzer.analyze`` over the sentences, one at a time
  (``--single-repeat`` passes)
- ``batch``: seconds for ``Analyzer.reading_batch`` over the sentences repeated
  (``--batch-threads`` native threads; builds without it use ``analyze_batch``, and
  the report says which)

The verdict uses the median over rounds of ``candidate / baseline`` time per metric.
A metric fails only when that ratio exceeds ``1 + --threshold`` (default 0.25): small
differences are reported. Use ``--report-only`` on shared runners: a measured
regression is still recorded, but timing alone does not fail the command. Input
and measurement failures remain errors in that mode.

With --model-path both builds use one offline model and compare output digests.
By default each build uses the model release it pins (``pymecari.models.MODEL_RELEASE``): the
unmeasured first run of each build may download it, even with ``PYMECARI_OFFLINE=1``.
When the two releases differ (a model update), the report says so: the ratios then
include the effect of the new model, not only of the code.

    python benchmarks/ab_regress.py --baseline old.whl --candidate new.whl \\
        --out benchmarks/results/ab_regress.json

Standard library only. Exit status: 0 ok, 1 regression, 2 usage / setup error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import venv
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import REPO_ROOT, environment_info

SENTENCES_TSV = REPO_ROOT / "tests" / "data" / "test_sentences.tsv"
METRICS = ("single", "batch")

# Runs inside each venv; prints one JSON line. argv: sentences file, model, repeat, threads.
_WORKER = r"""
import hashlib, json, sys, time
from pathlib import Path
import pymecari
from pymecari import models
path, model, repeat, threads = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
single_repeat = int(sys.argv[5])
texts = [t for t in open(path, encoding="utf-8").read().split("\n") if t]
shared = sys.argv[6]
a = pymecari.Analyzer(model, model_path=shared, offline=True) if shared else pymecari.Analyzer(model)
if hasattr(a, "reading_batch"):
    readings = lambda xs: a.reading_batch(xs, num_threads=threads)
    batch_api = "reading_batch"
else:  # builds before reading_batch: the closest equivalent
    readings = lambda xs: [r.pron for r in a.analyze_batch(xs, num_threads=threads)]
    batch_api = "analyze_batch"
for t in texts[:50]:
    a.analyze(t)
readings(texts)
cpu_start = time.process_time()
t0 = time.perf_counter()
for _ in range(single_repeat):
    for t in texts:
        a.analyze(t)
single = time.perf_counter() - t0
single_cpu = time.process_time() - cpu_start
many = texts * repeat
cpu_start = time.process_time()
t0 = time.perf_counter()
out = readings(many)
batch = time.perf_counter() - t0
batch_cpu = time.process_time() - cpu_start
if not many or len(out) != len(many):
    raise ValueError("missing batch output")
memory = {}
rollup = Path("/proc/self/smaps_rollup")
if rollup.is_file():
    for line in rollup.read_text().splitlines():
        key, _, value = line.partition(":")
        if key in ("Rss", "Pss"):
            memory[key.lower() + "_kib"] = int(value.split()[0])
output_digest = hashlib.sha256(json.dumps(out, ensure_ascii=False).encode()).hexdigest()
model_digest = None
if shared:
    with open(shared, "rb") as stream:
        model_digest = hashlib.file_digest(stream, "sha256").hexdigest()
print(json.dumps({"single_cpu_s": single_cpu, "batch_cpu_s": batch_cpu,
                  "single": single, "model_sha256": model_digest,
                  "output_sha256": output_digest, **memory, "batch": batch, "version": pymecari.__version__,
                  "model_release": models.MODEL_RELEASE,
                  "texts": len(texts), "batch_texts": len(many), "batch_api": batch_api}))
"""


def load_sentences(path: Path) -> list[str]:
    """Texts of tests/data/test_sentences.tsv (omit empty texts as in the timed worker)."""
    out: list[str] = []
    header = False
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line or line.startswith("#"):
            continue
        if not header:
            header = True
            continue
        cols = line.split("\t")
        if len(cols) >= 3 and cols[2] and "\\" not in cols[2]:  # noqa: PLR2004
            out.append(cols[2])
    return out


def make_venv(root: Path, wheel: Path) -> Path:
    venv.EnvBuilder(with_pip=True, clear=True).create(root)
    py = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [
            str(py),
            "-m",
            "pip",
            "install",
            "-q",
            "--no-cache-dir",
            "--disable-pip-version-check",
            str(wheel),
        ],
        check=True,
    )
    return py


def run_once(
    py: Path, texts_file: Path, args: argparse.Namespace, *, allow_download: bool = False
) -> dict[str, Any]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYMECARI_NATIVE_LIB", None)
    if allow_download:  # the build's own model release (SHA-256 verified by pymecari)
        env.pop("PYMECARI_OFFLINE", None)
    out = subprocess.run(  # noqa: PLW1510 - the status is checked below, with stderr
        [
            str(py),
            "-I",
            "-c",
            _WORKER,
            str(texts_file),
            args.model,
            str(args.batch_repeat),
            str(args.batch_threads),
            str(args.single_repeat),
            str(args.model_path.resolve()) if args.model_path else "",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tempfile.gettempdir(),
    )
    if out.returncode != 0:
        sys.stderr.write(out.stderr)
        raise SystemExit(f"ab_regress: the benchmark failed in {py} (exit {out.returncode})")
    result: dict[str, Any] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--baseline", type=Path, required=True, help="baseline wheel (.whl)")
    ap.add_argument("--candidate", type=Path, required=True, help="candidate wheel (.whl)")
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--model-path", type=Path, help="one trusted model shared by both builds")
    ap.add_argument("--rounds", type=int, default=6, help="rounds (each measures both builds)")
    ap.add_argument("--single-repeat", type=int, default=3, help="passes over the texts (single)")
    ap.add_argument("--batch-repeat", type=int, default=20, help="copies of the texts (batch)")
    ap.add_argument("--batch-threads", type=int, default=2)
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument(
        "--report-only",
        action="store_true",
        help="report measured regressions without failing for timing (shared runners)",
    )
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None, help="JSON report (Markdown next to it)")
    args = ap.parse_args()
    for w in (args.baseline, args.candidate):
        if not w.is_file():
            print(f"ab_regress: {w} not found", file=sys.stderr)
            return 2
    if args.rounds < 2:  # noqa: PLR2004
        print("ab_regress: --rounds must be >= 2", file=sys.stderr)
        return 2

    work = args.work_dir or Path(tempfile.mkdtemp(prefix="ab-regress-"))
    work.mkdir(parents=True, exist_ok=True)
    texts_file = work / "texts.txt"
    texts = load_sentences(SENTENCES_TSV)
    texts_file.write_text("\n".join(texts) + "\n", encoding="utf-8")
    builds = {
        "baseline": make_venv(work / "venv-baseline", args.baseline),
        "candidate": make_venv(work / "venv-candidate", args.candidate),
    }
    # One unmeasured run each: model download / decompression happens here.
    releases = {
        name: run_once(py, texts_file, args, allow_download=True)["model_release"]
        for name, py in builds.items()
    }
    same_model = bool(args.model_path) or releases["baseline"] == releases["candidate"]
    if not same_model:
        print(
            f"ab_regress: note: the model releases differ ({releases['baseline']} -> "
            f"{releases['candidate']}); the ratios include the effect of the new model",
            flush=True,
        )

    rounds: list[dict[str, Any]] = []
    for i in range(args.rounds):
        order = ("baseline", "candidate") if i % 2 == 0 else ("candidate", "baseline")
        r = {name: run_once(builds[name], texts_file, args) for name in order}
        r["order"] = list(order)
        rounds.append(r)
        print(
            f"round {i + 1}: "
            + ", ".join(f"{m} {r['candidate'][m] / r['baseline'][m]:.3f}" for m in METRICS),
            flush=True,
        )

    if args.model_path:
        for key in ("model_sha256", "output_sha256"):
            digests = {r[name].get(key) for r in rounds for name in builds}
            if len(digests) != 1 or not all(digests):
                raise ValueError(f"missing or inconsistent {key} in paired measurements")
    verdict: dict[str, Any] = {}
    failed = []
    for m in METRICS:
        ratios = [r["candidate"][m] / r["baseline"][m] for r in rounds]
        med = statistics.median(ratios)
        bad = med > 1 + args.threshold
        verdict[m] = {
            "median_ratio": med,
            "mad_ratio": statistics.median(abs(ratio - med) for ratio in ratios),
            "min_ratio": min(ratios),
            "max_ratio": max(ratios),
            "baseline_median_s": statistics.median(r["baseline"][m] for r in rounds),
            "candidate_median_s": statistics.median(r["candidate"][m] for r in rounds),
            "regression": bad,
        }
        if bad:
            failed.append(m)

    report = {
        "environment": environment_info(),
        "settings": {
            "model": args.model,
            "rounds": args.rounds,
            "texts": len(texts),
            "single_repeat": args.single_repeat,
            "batch_repeat": args.batch_repeat,
            "batch_threads": args.batch_threads,
            "threshold": args.threshold,
            "report_only": args.report_only,
            "shared_model": bool(args.model_path),
            "baseline_sha256": file_sha256(args.baseline),
            "candidate_sha256": file_sha256(args.candidate),
            "input_sha256": file_sha256(texts_file),
            "affinity": sorted(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else None,
            "baseline_wheel": args.baseline.name,
            "candidate_wheel": args.candidate.name,
            "baseline_model_release": releases["baseline"],
            "candidate_model_release": releases["candidate"],
        },
        "verdict": verdict,
        "rounds": rounds,
        "regression": bool(failed),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    lines = [
        "| metric | baseline (median s) | candidate (median s) "
        "| candidate / baseline (median, min–max) | verdict |",
        "|---|---:|---:|---:|---|",
    ]
    for m in METRICS:
        v = verdict[m]
        lines.append(
            f"| {m} | {v['baseline_median_s']:.3f} | {v['candidate_median_s']:.3f} | "
            f"{v['median_ratio']:.3f} ({v['min_ratio']:.3f}–{v['max_ratio']:.3f}) | "
            f"{'❌ slower than +' + format(args.threshold, '.0%') if v['regression'] else 'ok'} |"
        )
    if not same_model:
        lines += [
            "",
            f"Model releases differ: baseline `{releases['baseline']}`, candidate "
            f"`{releases['candidate']}`. The ratios include the effect of the new model.",
        ]
    if args.model_path:
        lines.extend(["", "Model and batch output digests match across all measured runs."])
    for metric in METRICS:
        cpu = metric + "_cpu_s"
        if all(cpu in r[name] for r in rounds for name in builds):
            times = [
                statistics.median(r[name][cpu] for r in rounds)
                for name in ("baseline", "candidate")
            ]
            lines.extend(
                [
                    "",
                    f"Median {metric} process CPU seconds (baseline / candidate) {times[0]:.4f} / {times[1]:.4f}",
                ]
            )
    for key in ("rss_kib", "pss_kib"):
        if all(r[side].get(key) for r in rounds for side in builds):
            values = [statistics.median(r[side][key] for r in rounds) for side in builds]
            lines.extend(
                ["", f"Retained batch {key} (baseline / candidate) {values[0]} / {values[1]}"]
            )
    md = "\n".join(lines) + "\n"
    print(md)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        args.out.with_suffix(".md").write_text(md, encoding="utf-8")
    if failed:
        print(f"ab_regress: regression in {', '.join(failed)}", file=sys.stderr)
        return 0 if args.report_only else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
