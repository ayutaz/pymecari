"""Add readings and accents to a Hugging Face ``datasets.Dataset``.

Needs ``pip install datasets`` (not a pymecari dependency).

    python examples/hf_datasets.py [FILE] [--num-proc N] [--out OUT.parquet]

FILE has one text per line (built-in samples without FILE). The columns added are:

- ``pron``: hiragana pronunciation of the whole text
- ``accent_prons`` / ``accent_types``: one entry per accent phrase; ``accent_types``
  holds the 1-based accent nucleus, ``0`` for heiban (flat) and ``None`` when unknown
- ``phonemes``: space-separated phonemes (the same as :func:`pymecari.g2p`)

Notes:

- ``map(batched=True)`` hands a list of texts to one ``analyze_batch`` call, which
  runs the texts in parallel native threads.
- With ``--num-proc N``, each worker process loads the model once (lazily, on its
  first batch). The decompressed model file is memory-mapped, so the processes
  share its pages. Do not create an ``Analyzer`` in the parent before ``map``: a
  forked child must not inherit an engine whose threads ran in the parent.
- The parent only prepares the model files (``ensure_model_bin``), so the workers
  do not download or decompress at the same time.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

import pymecari
from pymecari.models import ensure_model_bin
from pymecari.phonemes import to_phonemes

MODEL = "prons_pitch"

SAMPLES = [
    "吾輩は猫である。",
    "名前はまだ無い。",
    "東京都庁は新宿にあります。",
    "2026年12月15日に発表された。",
    "橋の端で箸を使う。",
]

# Threads per worker process; set in main() before map() starts the workers.
_THREADS: int | None = None


def add_readings(batch: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """``Dataset.map(batched=True)`` function: one native batch call per batch."""
    analyzer = pymecari.get_shared_analyzer(MODEL)
    results = analyzer.analyze_batch(batch["text"], num_threads=_THREADS)
    return {
        "pron": [r.pron for r in results],
        "accent_prons": [[p.pron for p in r.accent_phrases] for r in results],
        "accent_types": [[p.accent_type for p in r.accent_phrases] for r in results],
        "phonemes": [" ".join(to_phonemes(r)) for r in results],
    }


def main() -> None:
    from datasets import Dataset  # noqa: PLC0415  (optional dependency)

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file", nargs="?", type=Path)
    ap.add_argument("--num-proc", type=int, default=1)
    ap.add_argument("--batch-size", type=int, default=1000)
    ap.add_argument("--out", type=Path, help="write the result as Parquet")
    args = ap.parse_args()

    if args.file:
        lines = args.file.read_text(encoding="utf-8").splitlines()
        texts = [line for line in lines if line.strip()]
    else:
        texts = SAMPLES
    ds = Dataset.from_dict({"text": texts})

    # Download / decompress once in the parent, without creating an engine.
    pymecari.download_model(MODEL)
    ensure_model_bin(MODEL)

    global _THREADS  # noqa: PLW0603
    _THREADS = max(1, (os.cpu_count() or 1) // args.num_proc)

    ds = ds.map(
        add_readings,
        batched=True,
        batch_size=args.batch_size,
        num_proc=args.num_proc if args.num_proc > 1 else None,
    )
    print(ds)
    for row in ds.select(range(min(3, len(ds)))):
        print(
            row["text"],
            row["pron"],
            list(zip(row["accent_prons"], row["accent_types"], strict=True)),
        )
    if args.out:
        ds.to_parquet(str(args.out))
        print("wrote", args.out)


if __name__ == "__main__":
    main()
