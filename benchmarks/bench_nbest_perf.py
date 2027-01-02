"""Measure opt-in N-best batch overhead for a candidate wheel."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    from pymecari import Analyzer  # noqa: PLC0415 - benchmark target environment

    texts = [
        "東京へ行く。",
        "目下の課題は人手不足だ。",
        "このカレーは辛い。",
        "駅まで歩いて6分だ。",
    ] * 80
    rows = []
    with Analyzer("prons_pitch", offline=True) as analyzer:
        for k in (1, 2, 5, 10):
            analyzer.analyze_nbest_batch(texts[:4], k=k, num_threads=args.threads)
            samples = []
            counts = []
            for _ in range(args.repeat):
                start = time.perf_counter()
                candidates = analyzer.analyze_nbest_batch(texts, k=k, num_threads=args.threads)
                samples.append(time.perf_counter() - start)
                counts.append(sum(len(row) for row in candidates))
            median = statistics.median(samples)
            rows.append(
                {
                    "k": k,
                    "seconds": samples,
                    "median_seconds": median,
                    "rows_per_second": len(texts) / median,
                    "candidate_counts": counts,
                }
            )
    result = {"schema": "pymecari-v070-nbest-perf-v1", "rows": len(texts), "results": rows}
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)


if __name__ == "__main__":
    main()
