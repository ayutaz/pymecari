"""Per-stage time of one ``Analyzer.analyze`` call, measured from Python.

Splits the work pymecari does per text into:

  encode      str -> UTF-8 bytes
  native      ctypes call (compact JSON by default, like the public analyze API; C++ analysis + JSON
              serialization + crossing the C ABI + copying the buffer)
  decode      bytes -> str + json.loads
  build       _convert.build_result (offsets, PronPart/Token/AccentPhrase
              dataclasses, mora splitting through the lru_cache'd native call)
  phonemes    phonemes.to_phonemes(result)   (only what g2p() adds)

The C++ share of ``native`` is measured separately by the ``mecari_profile``
tool (results in docs/BENCHMARKS.md); native - C++ total = ctypes overhead.

  PYTHONPATH=src python benchmarks/profile_python.py --model prons_pitch \
      --input benchmarks/data/generated/synth-10k.txt --out result.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402


def _read_lines(path: Path, limit: int | None) -> list[str]:
    with open(path, encoding="utf-8", newline="\n") as f:
        source = itertools.islice(f, limit) if limit is not None else f
        return [ln[:-1] if ln.endswith("\n") else ln for ln in source]


def run(
    model: str,
    lines: list[str],
    *,
    warmup: int,
    repeat: int,
    model_path: str | None,
    output_format: str = "compact",
) -> dict[str, Any]:
    from pymecari import _native
    from pymecari._convert import build_result, build_result_compact
    from pymecari.analyzer import Analyzer
    from pymecari.phonemes import to_phonemes

    t0 = time.perf_counter()
    analyzer = Analyzer(model, model_path=model_path, offline=True)
    init_s = time.perf_counter() - t0
    engine = analyzer._engine  # NativeEngine
    lib = engine._lib
    info = analyzer.model_info
    split = analyzer._split_moras

    def one(text: str, acc: dict[str, float] | None) -> None:
        pc = time.perf_counter
        a = pc()
        data = text.encode("utf-8")
        b = pc()
        handle = engine._enter()
        try:
            if output_format == "compact":
                out = _native._call_out(
                    lib,
                    lib.mecari_engine_analyze,
                    (handle, data, len(data), _native.OUTPUT_COMPACT_JSON),
                    _native.AnalysisError,
                    "analysis",
                )
            else:
                out = _native._call_out(
                    lib,
                    lib.mecari_engine_analyze_json,
                    (handle, data, len(data)),
                    _native.AnalysisError,
                    "analysis",
                )
        finally:
            engine._exit()
        c = pc()
        raw = json.loads(out.decode("utf-8"))
        d = pc()
        result = (
            build_result_compact(raw, text, info)
            if output_format == "compact"
            else build_result(raw, text, info, split)
        )
        e = pc()
        to_phonemes(result)
        f = pc()
        if acc is not None:
            acc["encode"] += b - a
            acc["native"] += c - b
            acc["decode"] += d - c
            acc["build"] += e - d
            acc["phonemes"] += f - e
            acc["json_bytes"] += len(out)

    for _ in range(warmup):
        for t in lines:
            one(t, None)
    runs = []
    for _ in range(repeat):
        acc = dict.fromkeys(("encode", "native", "decode", "build", "phonemes", "json_bytes"), 0.0)
        w0 = time.perf_counter()
        for t in lines:
            one(t, acc)
        acc["wall"] = time.perf_counter() - w0
        runs.append(acc)

    # Public API end-to-end (analyze() and g2p()) for reference.
    def e2e(fn) -> float:
        w0 = time.perf_counter()
        for t in lines:
            fn(t)
        return time.perf_counter() - w0

    analyze_s = statistics.median(e2e(analyzer.analyze) for _ in range(repeat))
    g2p_s = statistics.median(e2e(analyzer.g2p) for _ in range(repeat))
    analyzer.close()

    n = len(lines)
    med = {k: statistics.median(r[k] for r in runs) for k in runs[0]}
    per_call_us = {
        k: med[k] / n * 1e6 for k in ("encode", "native", "decode", "build", "phonemes", "wall")
    }
    staged = sum(per_call_us[k] for k in ("encode", "native", "decode", "build", "phonemes"))
    return {
        "model": model,
        "output_format": output_format,
        "init_s": init_s,
        "n_texts": n,
        "chars": sum(len(t) for t in lines),
        "repeat": repeat,
        "warmup": warmup,
        "per_call_us": per_call_us,
        "share_pct": {
            k: 100 * per_call_us[k] / staged
            for k in ("encode", "native", "decode", "build", "phonemes")
        },
        "json_bytes_per_call": med["json_bytes"] / n,
        "analyze_us_per_call": analyze_s / n * 1e6,
        "g2p_us_per_call": g2p_s / n * 1e6,
        "split_moras_cache": _cache_info(),
    }


def _cache_info() -> dict[str, int]:
    from pymecari.analyzer import _cached_split_moras

    ci = _cached_split_moras.cache_info()
    return {"hits": ci.hits, "misses": ci.misses, "currsize": ci.currsize}


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--model", default="prons_pitch")
    ap.add_argument("--model-path", default=None)
    ap.add_argument(
        "--format",
        choices=["compact", "verbose"],
        default="compact",
        help="profile the current public path (compact) or legacy verbose JSON",
    )
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    lines = _read_lines(args.input, args.limit)
    res = run(
        args.model,
        lines,
        warmup=args.warmup,
        repeat=args.repeat,
        model_path=args.model_path,
        output_format=args.format,
    )
    res["env"] = C.environment_info()
    res["input"] = str(args.input)
    res["native_lib"] = os.environ.get("PYMECARI_NATIVE_LIB")
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        C.write_json(args.out, res)
    print(text)


if __name__ == "__main__":
    main()
