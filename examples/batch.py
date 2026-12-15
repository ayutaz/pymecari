"""Analyze many sentences with one Analyzer and several threads.

ctypes releases the GIL during native calls, so ``analyze_batch(num_threads=...)``
runs sentences in parallel inside one process.

    python examples/batch.py [FILE]   # one sentence per line; built-in samples without FILE
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from pymecari import Analyzer

SAMPLES = [
    "吾輩は猫である。",
    "名前はまだ無い。",
    "東京都庁は新宿にあります。",
    "2026年12月15日に発表された。",
    "橋の端で箸を使う。",
]


def load_texts(argv: list[str]) -> list[str]:
    if len(argv) > 1:
        lines = Path(argv[1]).read_text(encoding="utf-8").splitlines()
        return [line for line in lines if line.strip()]
    return SAMPLES


def main(argv: list[str]) -> None:
    texts = load_texts(argv)
    with Analyzer("prons_pitch") as analyzer:
        print("model:", analyzer.model_info.name, analyzer.model_info.release)
        start = time.perf_counter()
        results = analyzer.analyze_batch(texts, num_threads=4)
        elapsed = time.perf_counter() - start

    for result in results:
        phrases = " / ".join(f"{p.pron}({p.accent_type})" for p in result.accent_phrases)
        print(f"{result.text}\t{phrases}")
    print(f"{len(texts)} sentences in {elapsed:.3f}s", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv)
