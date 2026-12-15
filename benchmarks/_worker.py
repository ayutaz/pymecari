"""Worker process for the benchmarks.

Every measurement runs in its own process so that memory numbers (RSS, peak RSS)
of one engine are not polluted by another. This script only depends on the
standard library plus the backend under test, so it can run inside the
pyopenjtalk / pyopenjtalk-plus virtual environments as well as in the pymecari one.

Usage (called by the orchestrators, not meant for direct use):

  python _worker.py perf-pymecari --model prons_pitch --model-path P --corpus C.json [--threads 1,2,4,8]
  python _worker.py init-only --backend pymecari --model prons_pitch --model-path P
  python _worker.py compare --backend pyopenjtalk --task kana --corpus C.json
  python _worker.py predict --backend pymecari --model prons_pitch --model-path P --inp S.jsonl --out O.jsonl

The last line on stdout is a JSON object with the results.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402

# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------


class OpenJTalkBackend:
    """pyopenjtalk or pyopenjtalk-plus (both import as `pyopenjtalk`)."""

    def __init__(self) -> None:
        import pyopenjtalk  # noqa: F401  (pyopenjtalk-plus loads the dictionary at import time)

        self.mod = pyopenjtalk
        # Force dictionary / MeCab / NJD initialisation (pyopenjtalk loads lazily on first call).
        pyopenjtalk.g2p("初期化", kana=True)

    def describe(self) -> dict[str, Any]:
        try:
            from importlib.metadata import distributions

            names = {d.metadata["Name"].lower(): d.version for d in distributions()}
        except Exception:
            names = {}
        dist = "pyopenjtalk-plus" if "pyopenjtalk-plus" in names else "pyopenjtalk"
        return {
            "backend": dist,
            "version": names.get(dist, getattr(self.mod, "__version__", None)),
            "onnxruntime": names.get("onnxruntime"),
            "dict_dir": str(getattr(self.mod, "OPEN_JTALK_DICT_DIR", b"").decode("utf-8", "replace")
                            if isinstance(getattr(self.mod, "OPEN_JTALK_DICT_DIR", None), bytes)
                            else getattr(self.mod, "OPEN_JTALK_DICT_DIR", None)),
        }

    def kana(self, text: str) -> Any:
        return self.mod.g2p(text, kana=True)

    def accent(self, text: str) -> Any:
        return self.mod.extract_fullcontext(text)

    def predict(self, text: str) -> dict[str, Any]:
        kana = self.mod.g2p(text, kana=True)
        labels = self.mod.extract_fullcontext(text)
        phrases = C.phrases_from_fullcontext(labels)
        moras = C.split_moras(C.kana_only(kana))
        total = sum(p["moras"] for p in phrases)
        out_phrases = []
        pos = 0
        for p in phrases:
            seg = moras[pos : pos + p["moras"]]
            pos += p["moras"]
            out_phrases.append({"moras": seg, "accent": p["accent"]})
        return {
            "pron": C.kana_only(kana),
            "phrases": out_phrases,
            "mora_count_mismatch": total != len(moras),
        }


class PymecariBackend:
    def __init__(self, model: str, model_path: str | None) -> None:
        from pymecari import Analyzer

        kwargs: dict[str, Any] = {"offline": True}
        if model_path:
            kwargs["model_path"] = model_path
        self.analyzer = Analyzer(model, **kwargs)
        self.model = model

    def describe(self) -> dict[str, Any]:
        import pymecari

        d: dict[str, Any] = {"backend": "pymecari", "version": getattr(pymecari, "__version__", None),
                             "model": self.model}
        try:
            d["model_info"] = self.analyzer.model_info.to_dict()
        except Exception:
            pass
        return d

    def kana(self, text: str) -> Any:
        return self.analyzer.analyze(text).pron

    def accent(self, text: str) -> Any:
        return self.analyzer.analyze(text)

    def predict(self, text: str) -> dict[str, Any]:
        r = self.analyzer.analyze(text)
        phrases = []
        for ph in r.accent_phrases:
            phrases.append({"moras": [C.hira_to_kata(m) for m in ph.moras], "accent": ph.accent_type})
        return {"pron": C.kana_only(r.pron), "phrases": phrases, "mora_count_mismatch": False}


def make_backend(name: str, model: str | None, model_path: str | None):
    if name in ("pyopenjtalk", "pyopenjtalk-plus"):
        return OpenJTalkBackend()
    if name == "pymecari":
        if not model:
            raise SystemExit("--model is required for pymecari")
        return PymecariBackend(model, model_path)
    raise SystemExit(f"unknown backend {name}")


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------


def _mem_snapshot() -> dict[str, Any]:
    peak, method = C.peak_rss_bytes()
    return {"rss_bytes": C.current_rss_bytes(), "peak_rss_bytes": peak, "peak_method": method}


def _timed_init(args) -> tuple[Any, dict[str, Any]]:
    mem_start = _mem_snapshot()
    t0 = time.perf_counter()
    backend = make_backend(args.backend, args.model, args.model_path)
    init_s = time.perf_counter() - t0
    mem_init = _mem_snapshot()
    return backend, {"init_s": init_s, "mem_start": mem_start, "mem_after_init": mem_init}


def _latency_run(fn, corpus: list[str], warmup: int, repeat: int) -> dict[str, Any]:
    for i in range(warmup):
        fn(corpus[i % len(corpus)])
    times: list[float] = []
    by_bucket: dict[str, list[float]] = {}
    for _ in range(repeat):
        for s in corpus:
            t0 = time.perf_counter()
            fn(s)
            dt = time.perf_counter() - t0
            times.append(dt)
            by_bucket.setdefault(C.length_bucket(len(s)), []).append(dt)
    total_chars = sum(len(s) for s in corpus) * repeat
    summary = C.latency_summary(times)
    summary["chars_per_sec"] = total_chars / sum(times) if times else None
    return {
        "overall": summary,
        "by_length": {k: C.latency_summary(v) for k, v in sorted(by_bucket.items(), key=lambda kv: int(kv[0].split("-")[0].rstrip("+")))},
    }


def mode_init_only(args) -> dict[str, Any]:
    backend, res = _timed_init(args)
    t0 = time.perf_counter()
    if args.backend == "pymecari":
        backend.analyzer.analyze("最初の文です。")
    else:
        backend.kana("最初の文です。")
    res["first_call_s"] = time.perf_counter() - t0
    res["describe"] = backend.describe()
    return res


def mode_perf_pymecari(args) -> dict[str, Any]:
    args.backend = "pymecari"
    corpus: list[str] = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
    backend, res = _timed_init(args)
    a = backend.analyzer
    t0 = time.perf_counter()
    a.analyze("最初の文です。")
    res["first_call_s"] = time.perf_counter() - t0
    res["describe"] = backend.describe()
    res["single"] = _latency_run(a.analyze, corpus, args.warmup, args.repeat)
    res["mem_after_single"] = _mem_snapshot()
    batch: dict[str, Any] = {}
    for t in [int(x) for x in args.threads.split(",") if x]:
        a.analyze_batch(corpus[: min(len(corpus), 32)], num_threads=t)  # warm-up threads
        runs = []
        for _ in range(args.batch_repeat):
            t0 = time.perf_counter()
            out = a.analyze_batch(corpus, num_threads=t)
            runs.append(time.perf_counter() - t0)
            assert len(out) == len(corpus)
        best = min(runs)
        med = sorted(runs)[len(runs) // 2]
        batch[str(t)] = {
            "sentences": len(corpus),
            "runs_s": runs,
            "median_s": med,
            "sentences_per_sec_median": len(corpus) / med,
            "sentences_per_sec_best": len(corpus) / best,
        }
    res["batch"] = batch
    res["mem_after_batch"] = _mem_snapshot()
    a.close()
    return res


def mode_compare(args) -> dict[str, Any]:
    corpus: list[str] = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
    backend, res = _timed_init(args)
    fn = backend.kana if args.task == "kana" else backend.accent
    t0 = time.perf_counter()
    fn("最初の文です。")
    res["first_call_s"] = time.perf_counter() - t0
    res["describe"] = backend.describe()
    res["latency"] = _latency_run(fn, corpus, args.warmup, args.repeat)
    res["mem_end"] = _mem_snapshot()
    return res


def mode_predict(args) -> dict[str, Any]:
    backend, res = _timed_init(args)
    res["describe"] = backend.describe()
    n = 0
    errors = 0
    with open(args.inp, encoding="utf-8") as fin, open(args.out, "w", encoding="utf-8") as fout:
        for line in fin:
            item = json.loads(line)
            try:
                pred = backend.predict(item["text"])
            except Exception as e:  # record and continue
                pred = {"error": f"{type(e).__name__}: {e}"}
                errors += 1
            pred["id"] = item["id"]
            fout.write(json.dumps(pred, ensure_ascii=False) + "\n")
            n += 1
    res["n"] = n
    res["errors"] = errors
    return res


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["perf-pymecari", "init-only", "compare", "predict"])
    p.add_argument("--backend", default="pymecari")
    p.add_argument("--model")
    p.add_argument("--model-path")
    p.add_argument("--corpus")
    p.add_argument("--task", choices=["kana", "accent"])
    p.add_argument("--threads", default="1,2,4,8")
    p.add_argument("--warmup", type=int, default=50)
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--batch-repeat", type=int, default=3)
    p.add_argument("--inp")
    p.add_argument("--out")
    args = p.parse_args()
    fn = {
        "perf-pymecari": mode_perf_pymecari,
        "init-only": mode_init_only,
        "compare": mode_compare,
        "predict": mode_predict,
    }[args.mode]
    res = fn(args)
    res["ok"] = True
    res["python"] = sys.version.split()[0]
    sys.stdout.write("\n" + json.dumps(res, default=str) + "\n")  # ASCII-only: safe on any console encoding


if __name__ == "__main__":
    main()
