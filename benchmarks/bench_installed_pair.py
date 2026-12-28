"""Interleave two isolated installed wheels using the same local model and texts (Linux)."""

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path


def sample(args):
    start = time.perf_counter()
    import pymecari

    imported = time.perf_counter()
    texts = json.load(sys.stdin)
    start_model = time.perf_counter()
    analyzer = pymecari.Analyzer("prons_pitch", model_path=args.model, offline=True)
    first = analyzer.analyze(texts[0])
    initialized = time.perf_counter()
    if not first.pron:
        raise ValueError("no pronunciation")
    fn = analyzer.analyze_batch if args.mode == "full" else analyzer.pronunciation_batch
    fn(texts, num_threads=args.threads)
    times = []
    for _ in range(5):
        before = time.perf_counter()
        outputs = fn(texts, num_threads=args.threads)
        times.append(time.perf_counter() - before)
        if len(outputs) != len(texts):
            raise RuntimeError("partial output")
        del outputs
    outputs = fn(texts, num_threads=args.threads)
    memory = {}
    for line in Path("/proc/self/smaps_rollup").read_text().splitlines():
        if line.startswith(("Rss:", "Pss:")):
            key, value, _ = line.split()
            memory[key[:-1]] = int(value)
    if args.mode == "full":
        outputs = [result.to_dict() for result in outputs]
        for item in outputs:
            item.pop("model", None)
    native = Path(pymecari.__file__).parent / "_lib/libmecari_capi.so"
    print(
        json.dumps(
            {
                "version": pymecari.__version__,
                "python": platform.python_version(),
                "native_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
                "import_s": imported - start,
                "first_s": initialized - start_model,
                "median_s": statistics.median(times),
                "trials_s": times,
                "resident_kib": memory,
                "output_sha256": hashlib.sha256(
                    json.dumps(outputs, sort_keys=True).encode()
                ).hexdigest(),
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--mode", choices=["full", "pron"])
    parser.add_argument("--threads", type=int)
    args = parser.parse_args()
    if args.mode:
        sample(args)
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import compare_with_cli as parity

    source = Path(__file__).resolve().parents[1] / "tests/data/test_sentences.tsv"
    units, _ = parity.build_units(parity.load_sentences(source))
    texts = [u.text for u in units] * 2
    data = json.dumps(texts).encode()
    result = {
        "cpu": next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "platform": platform.platform(),
        "affinity": sorted(os.sched_getaffinity(0)),
        "model_sha256": hashlib.sha256(args.model.read_bytes()).hexdigest(),
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "rows": len(texts),
        "samples": [],
    }
    for index in range(5):
        for threads in (1, 4):
            for mode in ("pron", "full"):
                for py in (
                    [args.baseline, sys.executable]
                    if index % 2 == 0
                    else [sys.executable, args.baseline]
                ):
                    cmd = [
                        str(py),
                        "-I",
                        str(Path(__file__).resolve()),
                        "--model",
                        str(args.model),
                        "--mode",
                        mode,
                        "--threads",
                        str(threads),
                    ]
                    record = json.loads(subprocess.check_output(cmd, input=data, timeout=180))
                    result["samples"].append(dict(record, threads=threads, mode=mode, repeat=index))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for mode in ("pron", "full"):
        digests = {v["output_sha256"] for v in result["samples"] if v["mode"] == mode}
        if len(digests) != 1:
            raise RuntimeError(f"{mode} outputs differ")


if __name__ == "__main__":
    main()
