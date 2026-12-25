"""Compare warm native payloads and Python allocations on an offline prons_pitch model."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import statistics
import time
import tracemalloc
from pathlib import Path

from pymecari import Analyzer, _native, models
from pymecari._convert import build_result, build_result_compact

TEXTS = [
    "東京の23区",
    "令和六年三月三日、午後三時に出発します。",
    "京都へ行く。",
    "今日は晴れです。" * 10,
] * 16


def measure(fn):
    fn()
    seconds = []
    for _ in range(5):
        start = time.perf_counter()
        values = fn()
        seconds.append(time.perf_counter() - start)
        del values
    tracemalloc.start()
    values = fn()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "rows": len(values),
        "median_s": statistics.median(seconds),
        "warm_s": seconds,
        "peak_traced_bytes": peak,
    }


def run(a: Analyzer):
    engine = a._engine

    def native(fmt):
        return [engine.analyze_raw(text, fmt) for text in TEXTS]

    raw = native(_native.OUTPUT_JSON)
    compact = native(_native.OUTPUT_COMPACT_JSON)
    pron = native(_native.OUTPUT_PRON)
    formats = [
        ("json", _native.OUTPUT_JSON),
        ("compact", _native.OUTPUT_COMPACT_JSON),
        ("pron", _native.OUTPUT_PRON),
    ]
    payloads = [("json", raw), ("compact", compact), ("pron", pron)]
    if _native.abi_minor_version() >= 10:
        formats.append(("parts", _native.OUTPUT_PARTS_JSON))
        payloads.append(("parts", native(_native.OUTPUT_PARTS_JSON)))

    def decode_full():
        return [
            build_result(json.loads(buf), text, a._model_info, a._split_moras)
            for buf, text in zip(raw, TEXTS, strict=True)
        ]

    def decode_compact():
        return [
            build_result_compact(json.loads(buf), text, a._model_info)
            for buf, text in zip(compact, TEXTS, strict=True)
        ]

    base = decode_full()
    if base != decode_compact() or [r.pron for r in base] != [buf.decode() for buf in pron]:
        raise ValueError("payload mismatch")

    def selected(fields):
        return a.analyze_batch_fields(TEXTS, fields, num_threads=1)

    if selected("full") != [x.to_dict() for x in base] or selected("pron") != [
        {"pron": x.pron} for x in base
    ]:
        raise ValueError("selected output mismatch")
    for field in ("accent", "tokens", "pron,normalized"):
        reference = [
            {
                "accent_phrases": [
                    {"pron": p.pron, "accent_type": p.accent_type, "mora_count": p.mora_count}
                    for p in x.accent_phrases
                ]
            }
            if field == "accent"
            else {"tokens": [t.to_dict() for t in x.tokens]}
            if field == "tokens"
            else {"pron": x.pron, "normalized_text": x.normalized_text}
            for x in base
        ]
        if selected(field) != reference:
            raise ValueError(f"selected {field} mismatch")
    return {
        "ffi_payload_bytes": {k: sum(map(len, v)) for k, v in payloads},
        "native_and_transfer": {
            name: measure(lambda fmt=fmt: native(fmt)) for name, fmt in formats
        },
        "decode_only": {"json": measure(decode_full), "compact": measure(decode_compact)},
        "batch_one_thread": {
            fields: measure(lambda fields=fields: selected(fields))
            for fields in ["pron", "accent", "pron,normalized", "tokens", "full"]
        },
    }


def main():
    with Analyzer("prons_pitch", offline=True) as analyzer:
        data = run(analyzer)
    data.update(
        {
            "os": platform.system(),
            "arch": platform.machine(),
            "cpu": platform.processor(),
            "python": platform.python_version(),
            "input": "4 repeated synthetic sentences x 16",
            "threads": 1,
            "model": models.resolve_model("prons_pitch").bin_sha256,
            "native_sha256": hashlib.sha256(
                Path(os.environ["PYMECARI_NATIVE_LIB"]).read_bytes()
            ).hexdigest(),
        }
    )
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
