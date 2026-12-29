"""Measure peak RSS in a fresh process and checksum the ordered phone lists."""

import argparse
import hashlib
import json
import os
import platform
import sys
from pathlib import Path
from time import perf_counter

import _common as C

import pymecari


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeat", type=int, default=30)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--mode", choices=("batch", "iter", "legacy"), default="batch")
    args = ap.parse_args()
    texts = [
        line.split("\t")[2]
        for line in (Path(__file__).parent / "data/hard_readings.tsv")
        .read_text(encoding="utf-8")
        .splitlines()
        if line and not line.startswith(("#", "id\t"))
    ] * args.repeat
    with pymecari.Analyzer("prons_pitch") as engine:
        engine.g2p(texts[0])
        start = perf_counter()
        if args.mode == "legacy":
            from pymecari.phonemes import to_phonemes  # noqa: PLC0415

            result = [
                list(to_phonemes(r)) for r in engine.analyze_batch(texts, num_threads=args.threads)
            ]
        elif args.mode == "iter":
            result = list(engine.g2p_iter(iter(texts), num_threads=args.threads))
        else:
            result = engine.g2p_batch(texts, num_threads=args.threads)
        elapsed = perf_counter() - start
        rss = C.peak_rss_bytes()
    print(
        json.dumps(
            dict(
                mode=args.mode,
                threads=args.threads,
                model="prons_pitch",
                rows=len(texts),
                seconds=elapsed,
                rows_s=len(texts) / elapsed,
                peak_rss=rss,
                platform=platform.platform(),
                cpu=platform.processor(),
                python=platform.python_version(),
                cpus=os.cpu_count(),
                gil=getattr(sys, "_is_gil_enabled", lambda: True)(),
                sha256=hashlib.sha256(json.dumps(result).encode()).hexdigest(),
            )
        )
    )


if __name__ == "__main__":
    main()
