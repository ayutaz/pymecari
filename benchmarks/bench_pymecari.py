"""Performance benchmark of pymecari (all four official models).

For each model, in separate processes:
  * model initialisation time (read cached .bin.xz + xz decompression + load), repeated
    in fresh processes (--init-runs) and summarised by median
  * single-sentence latency: mean / p50 / p95 / p99, sentences/sec, by input length
  * Analyzer.analyze_batch throughput with num_threads = 1, 2, 4, 8
  * RSS before / after initialisation and peak RSS (resource.getrusage; on Windows
    psutil is optional and the value is omitted when it is missing)
Also reports wheel size (--wheel) and model file sizes (compressed / decompressed).

  PYTHONPATH=src python benchmarks/bench_pymecari.py --out benchmarks/results [--quick]
"""

from __future__ import annotations

import argparse
import json
import lzma
import os
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402

WORKER = str(Path(__file__).resolve().parent / "_worker.py")


def _resolve_model_paths(python: str, env: dict[str, str], models: list[str]) -> dict[str, Any]:
    """Ask pymecari (in the target interpreter) where each model is cached; never downloads."""
    code = (
        "import json,sys\n"
        "from pymecari import models as m\n"
        "out={}\n"
        "for n in sys.argv[1:]:\n"
        "    p=m.model_path(n); spec=m.MODELS[n]\n"
        "    out[n]={'path':str(p),'cached':p.is_file(),'sha256':spec.sha256,'size':spec.size}\n"
        "print(json.dumps(out))\n"
    )
    import subprocess

    full_env = dict(os.environ)
    full_env.update(env)
    proc = subprocess.run([python, "-c", code, *models], capture_output=True, text=True, env=full_env)
    if proc.returncode != 0:
        raise RuntimeError("cannot import pymecari: " + proc.stderr[-2000:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _decompressed_size(path: Path) -> int | None:
    try:
        d = lzma.LZMADecompressor()
        total = 0
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                total += len(d.decompress(chunk))
        return total
    except Exception:
        return None


def run(out_dir: Path, *, quick: bool = False, wheel: str | None = None, models: list[str] | None = None,
        python: str | None = None, pythonpath: str | None = "auto", init_runs: int | None = None,
        threads: str = "1,2,4,8") -> dict[str, Any]:
    models = models or list(C.MODEL_NAMES)
    python = python or sys.executable
    if pythonpath == "auto":
        pythonpath = C.default_pymecari_pythonpath()
    env = C.pymecari_env(pythonpath)
    if init_runs is None:
        init_runs = 1 if quick else 5

    corpus = C.perf_corpus(quick=quick)
    tmp = Path(tempfile.mkdtemp(prefix="pymecari-bench-"))
    corpus_path = tmp / "corpus.json"
    corpus_path.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")

    result: dict[str, Any] = {
        "benchmark": "pymecari_performance",
        "environment": C.environment_info(),
        "settings": {
            "quick": quick,
            "corpus_sentences": len(corpus),
            "corpus_chars": sum(len(s) for s in corpus),
            "corpus_source": "benchmarks/data/hard_readings.tsv texts + concatenations of 2/4/8/16 sentences",
            "warmup": len(corpus),  # one full pass over the corpus
            "repeat": 1 if quick else 3,
            "batch_repeat": 1 if quick else 3,
            "threads": threads,
            "init_runs": init_runs,
            "pythonpath": pythonpath,
            "python": python,
        },
        "models": {},
    }

    if wheel:
        wp = Path(wheel)
        result["wheel"] = {"path": str(wp), "bytes": wp.stat().st_size if wp.is_file() else None}

    try:
        paths = _resolve_model_paths(python, env, models)
    except Exception as e:
        result["error"] = str(e)
        return result

    for name in models:
        info = paths[name]
        entry: dict[str, Any] = {"path": info["path"], "cached": info["cached"]}
        if not info["cached"]:
            entry["error"] = "model is not cached; run pymecari.download_model(name) first"
            result["models"][name] = entry
            continue
        mp = Path(info["path"])
        entry["file_bytes"] = mp.stat().st_size
        entry["decompressed_bytes"] = _decompressed_size(mp)
        common = [python, WORKER]
        # Full run: init + single-sentence latency + batch throughput.
        full = C.run_worker(
            [*common, "perf-pymecari", "--model", name, "--model-path", str(mp), "--corpus", str(corpus_path),
             "--threads", threads, "--warmup", str(result["settings"]["warmup"]),
             "--repeat", str(result["settings"]["repeat"]), "--batch-repeat", str(result["settings"]["batch_repeat"])],
            env=env,
        )
        entry["run"] = full
        # Extra fresh-process initialisations for a stable init-time number.
        inits = [full["init_s"]] if full.get("ok") else []
        init_details = []
        for _ in range(max(0, init_runs - 1)):
            r = C.run_worker([*common, "init-only", "--backend", "pymecari", "--model", name, "--model-path", str(mp)],
                             env=env)
            init_details.append(r)
            if r.get("ok"):
                inits.append(r["init_s"])
        entry["init_runs_s"] = inits
        entry["init_median_s"] = statistics.median(inits) if inits else None
        entry["init_extra_runs"] = init_details
        result["models"][name] = entry
        print(f"[bench_pymecari] {name}: ok={full.get('ok')} init_median={entry['init_median_s']}", file=sys.stderr)

    out_dir.mkdir(parents=True, exist_ok=True)
    C.write_json(out_dir / "bench_pymecari.json", result)
    (out_dir / "bench_pymecari.md").write_text(to_markdown(result), encoding="utf-8")
    return result


def _worker_python(res: dict[str, Any]) -> str:
    for e in res.get("models", {}).values():
        if e.get("run", {}).get("python"):
            return e["run"]["python"]
    return "?"


def to_markdown(res: dict[str, Any]) -> str:
    env = res["environment"]
    s = res["settings"]
    lines = [
        "## pymecari 性能",
        "",
        f"- 環境: {env['os']} {env['os_release']} / {env['machine']} / {env['cpu']} / "
        f"論理 CPU {env['cpu_count_logical']} / 計測側 Python {_worker_python(res)} / CI: {env['is_ci']}",
        f"- コーパス: {s['corpus_sentences']} 文（{s['corpus_chars']} 文字）、ウォームアップ {s['warmup']} 文（コーパス 1 周）、"
        f"繰り返し {s['repeat']}、quick={s['quick']}",
        "",
    ]
    if res.get("error"):
        lines += [f"**エラー**: {res['error']}", ""]
        return "\n".join(lines)
    if res.get("wheel"):
        lines += [f"- wheel: `{Path(res['wheel']['path']).name}` {C.mib(res['wheel']['bytes'])} MiB", ""]

    rows = []
    for name, e in res["models"].items():
        r = e.get("run", {})
        if not r.get("ok"):
            rows.append([name, C.mib(e.get("file_bytes")), C.mib(e.get("decompressed_bytes")), "失敗", "-", "-", "-", "-", "-", "-", "-"])
            continue
        o = r["single"]["overall"]
        rows.append([
            name, C.mib(e["file_bytes"]), C.mib(e["decompressed_bytes"]),
            C.fmt(e["init_median_s"] * 1e3, 0), C.fmt(o["mean_ms"], 3), C.fmt(o["p50_ms"], 3),
            C.fmt(o["p95_ms"], 3), C.fmt(o["p99_ms"], 3), C.fmt(o["sentences_per_sec"], 0),
            f"{C.mib(r['mem_start']['rss_bytes'])} → {C.mib(r['mem_after_init']['rss_bytes'])}",
            C.mib(r["mem_after_batch"]["peak_rss_bytes"]),
        ])
    lines += [
        "### 初期化と単文推論",
        "",
        C.md_table(["モデル", "ファイル MiB", "展開後 MiB", "初期化 ms（中央値）", "平均 ms", "p50 ms", "p95 ms",
                    "p99 ms", "文/秒", "RSS MiB（初期化前→後）", "Peak RSS MiB"], rows),
        "",
        "### 文長別（単文、p50 / p95 ms）",
        "",
    ]
    buckets: list[str] = []
    for e in res["models"].values():
        for b in e.get("run", {}).get("single", {}).get("by_length", {}):
            if b not in buckets:
                buckets.append(b)
    rows = []
    for name, e in res["models"].items():
        bl = e.get("run", {}).get("single", {}).get("by_length", {})
        rows.append([name] + [
            f"{C.fmt(bl[b]['p50_ms'], 3)} / {C.fmt(bl[b]['p95_ms'], 3)} (n={bl[b]['n']})" if b in bl else "-"
            for b in buckets
        ])
    lines += [C.md_table(["モデル"] + [f"{b} 文字" for b in buckets], rows), ""]
    lines += ["### analyze_batch スループット（文/秒、中央値）", ""]
    ths = s["threads"].split(",")
    rows = []
    for name, e in res["models"].items():
        bt = e.get("run", {}).get("batch", {})
        rows.append([name] + [C.fmt(bt[t]["sentences_per_sec_median"], 0) if t in bt else "-" for t in ths])
    lines += [C.md_table(["モデル"] + [f"threads={t}" for t in ths], rows), ""]
    pm = next((e["run"]["mem_after_batch"]["peak_method"] for e in res["models"].values() if e.get("run", {}).get("ok")), None)
    lines += [f"Peak RSS の取得方法: {pm}。各モデルは別プロセスで計測（Peak RSS はバッチ計測後の値）。", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=C.BENCH_DIR / "results")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--wheel", help="path to a built wheel (its size is reported)")
    ap.add_argument("--models", default=",".join(C.MODEL_NAMES))
    ap.add_argument("--python", help="interpreter that can import pymecari (default: this one)")
    ap.add_argument("--pythonpath", default="auto",
                    help="PYTHONPATH for pymecari workers ('auto' = src/ if it has a native library, '' = none)")
    ap.add_argument("--init-runs", type=int)
    ap.add_argument("--threads", default="1,2,4,8")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = run(a.out, quick=a.quick, wheel=a.wheel, models=a.models.split(","), python=a.python,
              pythonpath=a.pythonpath or None, init_runs=a.init_runs, threads=a.threads)
    print(to_markdown(res))
    if res.get("error") or not any(e.get("run", {}).get("ok") for e in res["models"].values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
