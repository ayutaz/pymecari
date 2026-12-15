"""Compare pymecari with pyopenjtalk and pyopenjtalk-plus on the same processing scope.

Tasks (each backend x task runs in its own fresh process):
  kana   : text -> katakana pronunciation
           pyopenjtalk.g2p(text, kana=True)  vs  Analyzer("prons").analyze(text).pron
  accent : text -> accent-annotated information
           pyopenjtalk.extract_fullcontext(text)  vs  Analyzer("prons_pitch").analyze(text)
           (full-context labels vs structured result with accent phrases; both include the
           whole front-end: normalisation, morphological analysis, reading, accent.)

Measured identically for every backend: initialisation (import + dictionary / model load,
first call excluded and reported separately), p50/p95/p99 latency after warm-up, RSS
before and after initialisation, peak RSS.

pyopenjtalk and pyopenjtalk-plus both install the import name `pyopenjtalk`, so each
runs in its own virtual environment (created with uv under .cache/bench-venvs/).

  PYTHONPATH=src python benchmarks/compare_openjtalk.py --out benchmarks/results [--quick]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402

WORKER = str(Path(__file__).resolve().parent / "_worker.py")
TASK_MODEL = {"kana": "prons", "accent": "prons_pitch"}
BACKENDS = ("pymecari", "pyopenjtalk", "pyopenjtalk-plus")


def run(out_dir: Path, *, quick: bool = False, backends: list[str] | None = None,
        venv_base: Path = C.DEFAULT_VENV_BASE, install: bool = True, python: str | None = None,
        pythonpath: str | None = "auto", runs: int | None = None) -> dict[str, Any]:
    backends = backends or list(BACKENDS)
    python = python or sys.executable
    if pythonpath == "auto":
        pythonpath = C.default_pymecari_pythonpath()
    runs = runs or (1 if quick else 3)
    corpus = C.perf_corpus(quick=quick)
    tmp = Path(tempfile.mkdtemp(prefix="pymecari-cmp-"))
    corpus_path = tmp / "corpus.json"
    corpus_path.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")
    # Warm-up = one full pass over the corpus (dictionary pages / caches become resident).
    warmup, repeat = len(corpus), (1 if quick else 3)

    result: dict[str, Any] = {
        "benchmark": "compare_openjtalk",
        "environment": C.environment_info(),
        "settings": {"quick": quick, "corpus_sentences": len(corpus), "corpus_chars": sum(map(len, corpus)),
                     "warmup": warmup, "repeat": repeat, "process_runs": runs},
        "backends": {},
    }

    interpreters: dict[str, tuple[str, dict[str, str]]] = {}
    for b in backends:
        try:
            if b == "pymecari":
                interpreters[b] = (python, C.pymecari_env(pythonpath))
                result["backends"][b] = {"python": python, "pythonpath": pythonpath}
            else:
                py = C.ensure_ojt_venv(b, venv_base, install=install)
                interpreters[b] = (str(py), {})
                result["backends"][b] = {
                    "python": str(py),
                    "packages": C.package_versions(py, ["pyopenjtalk", "pyopenjtalk-plus", "onnxruntime", "numpy"]),
                }
        except Exception as e:
            result["backends"][b] = {"error": f"{type(e).__name__}: {e}"}

    result["tasks"] = {}
    for task in ("kana", "accent"):
        result["tasks"][task] = {}
        for b in backends:
            if b not in interpreters:
                continue
            py, env = interpreters[b]
            cmd = [py, WORKER, "compare", "--backend", b, "--task", task, "--corpus", str(corpus_path),
                   "--warmup", str(warmup), "--repeat", str(repeat)]
            if b == "pymecari":
                cmd += ["--model", TASK_MODEL[task]]
            rs = [C.run_worker(cmd, env=env) for _ in range(runs)]
            good = [r for r in rs if r.get("ok")]
            entry: dict[str, Any] = {"runs": rs}
            if good:
                # Report the run with the median p50 (and median init across runs).
                good.sort(key=lambda r: r["latency"]["overall"]["p50_ms"])
                rep = good[len(good) // 2]
                inits = sorted(r["init_s"] for r in good)
                entry["summary"] = {
                    "init_median_s": inits[len(inits) // 2],
                    "first_call_s": rep["first_call_s"],
                    "latency": rep["latency"]["overall"],
                    "rss_start_bytes": rep["mem_start"]["rss_bytes"],
                    "rss_after_init_bytes": rep["mem_after_init"]["rss_bytes"],
                    "peak_rss_bytes": rep["mem_end"]["peak_rss_bytes"],
                    "describe": rep.get("describe"),
                }
            result["tasks"][task][b] = entry
            print(f"[compare_openjtalk] {task}/{b}: ok={len(good)}/{len(rs)}", file=sys.stderr)

    out_dir.mkdir(parents=True, exist_ok=True)
    C.write_json(out_dir / "compare_openjtalk.json", result)
    (out_dir / "compare_openjtalk.md").write_text(to_markdown(result), encoding="utf-8")
    return result


def to_markdown(res: dict[str, Any]) -> str:
    env = res["environment"]
    s = res["settings"]
    lines = [
        "## OpenJTalk 系との比較（速度・メモリ）",
        "",
        f"- 環境: {env['os']} {env['os_release']} / {env['machine']} / {env['cpu']} / CI: {env['is_ci']}",
        f"- コーパス: {s['corpus_sentences']} 文（{s['corpus_chars']} 文字）、ウォームアップ {s['warmup']} 文（コーパス 1 周）、"
        f"繰り返し {s['repeat']}、プロセス {s['process_runs']} 回（p50 が中央の回を採用）",
    ]
    for b, info in res["backends"].items():
        runs = [r for t in res.get("tasks", {}).values() for r in t.get(b, {}).get("runs", []) if r.get("ok")]
        pyv = f"Python {runs[0]['python']}" if runs else ""
        if "packages" in info:
            pk = ", ".join(f"{k} {v}" for k, v in info["packages"].items() if v)
            lines.append(f"- {b}: {pk}, {pyv}")
        elif "error" not in info:
            ver = (runs[0].get("describe") or {}).get("version") if runs else None
            lines.append(f"- {b}: {ver}, {pyv}")
        elif "error" in info:
            lines.append(f"- {b}: 準備に失敗 ({info['error']})")
    lines.append("")
    titles = {
        "kana": "(a) テキスト → カタカナ発音: `pyopenjtalk.g2p(kana=True)` / pymecari `prons`",
        "accent": "(b) テキスト → アクセント付き情報: `pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` の `analyze`",
    }
    for task, by_b in res.get("tasks", {}).items():
        lines += [f"### {titles[task]}", ""]
        rows = []
        for b, e in by_b.items():
            sm = e.get("summary")
            if not sm:
                err = e["runs"][0].get("error", "") if e.get("runs") else ""
                rows.append([b, f"失敗: {err[:80]}", "-", "-", "-", "-", "-", "-", "-"])
                continue
            lat = sm["latency"]
            rows.append([
                b, C.fmt(sm["init_median_s"] * 1e3, 0), C.fmt(sm["first_call_s"] * 1e3, 1),
                C.fmt(lat["p50_ms"], 3), C.fmt(lat["p95_ms"], 3), C.fmt(lat["p99_ms"], 3),
                C.fmt(lat["sentences_per_sec"], 0),
                f"{C.mib(sm['rss_start_bytes'])} → {C.mib(sm['rss_after_init_bytes'])}",
                C.mib(sm["peak_rss_bytes"]),
            ])
        lines += [C.md_table(["実装", "初期化 ms", "初回呼び出し ms", "p50 ms", "p95 ms", "p99 ms", "文/秒",
                              "RSS MiB（前→後）", "Peak RSS MiB"], rows), ""]
    lines += [
        "初期化 = import + 辞書/モデル読み込み（pyopenjtalk は辞書のダウンロードを計測前に済ませる。"
        "pymecari はキャッシュ済み .bin.xz の展開を含む）。各実装・各タスクを別プロセスで計測。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=C.BENCH_DIR / "results")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--backends", default=",".join(BACKENDS))
    ap.add_argument("--venv-base", type=Path, default=C.DEFAULT_VENV_BASE)
    ap.add_argument("--no-install", action="store_true", help="do not create the OpenJTalk venvs")
    ap.add_argument("--python", help="interpreter that can import pymecari")
    ap.add_argument("--pythonpath", default="auto")
    ap.add_argument("--runs", type=int, help="fresh processes per backend and task")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = run(a.out, quick=a.quick, backends=a.backends.split(","), venv_base=a.venv_base,
              install=not a.no_install, python=a.python, pythonpath=a.pythonpath or None, runs=a.runs)
    print(to_markdown(res))


if __name__ == "__main__":
    main()
