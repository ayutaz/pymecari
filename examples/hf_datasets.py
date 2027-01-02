"""Add readings and accents to a Hugging Face ``datasets.Dataset``.

Needs ``pip install datasets`` (not a pymecari dependency).

    python examples/hf_datasets.py [FILE] [--num-proc N] [--pron-only] [--out OUT.parquet]

FILE has one text per line (built-in samples without FILE). The columns added are:

- ``pron``: hiragana pronunciation of the whole text
- ``accent_prons`` / ``accent_types``: one entry per accent phrase; ``accent_types``
  holds the 1-based accent nucleus, ``0`` for heiban (flat) and ``None`` when unknown
- ``phonemes``: space-separated phonemes (the same as :func:`pymecari.g2p`)

With ``--pron-only`` only ``pron`` is added, through ``reading_batch`` (no full
results are built, which is faster).

Notes:

- ``map(batched=True)`` hands a list of texts to one ``analyze_batch`` /
  ``reading_batch`` call, which runs the texts in parallel native threads.
- Each process creates its own ``Analyzer`` on its first batch (:func:`analyzer`):
  nothing native is pickled or inherited, so ``num_proc`` works with fork, spawn
  and forkserver. The decompressed model file is memory-mapped, so the processes
  share its pages. The parent only prepares the model files
  (``ensure_model_bin``), so the workers do not download or decompress at the same
  time.
- The threads per process are passed with ``fn_kwargs`` (a global set in the
  parent would not reach spawned workers).
- ``fn_kwargs`` also carries :func:`cache_tag` (pymecari version and model), which
  ``datasets`` hashes into the cache fingerprint of ``map``: after updating pymecari
  or the model, a cached result of the old one is not reused.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from pymecari.phonemes import to_phonemes

MODEL = "prons_pitch"

SAMPLES = [
    "吾輩は猫である。",
    "名前はまだ無い。",
    "東京都庁は新宿にあります。",
    "2026年12月15日に発表された。",
    "橋の端で箸を使う。",
]

#: One analyzer per process id (a forked child does not use its parent's).
_analyzers: dict[int, Any] = {}


def analyzer() -> Any:
    """This process's analyzer, created on first use (in each ``map`` worker too)."""
    import pymecari  # noqa: PLC0415 - keep the transform pickleable

    pid = os.getpid()
    found = _analyzers.get(pid)
    if found is None:
        found = _analyzers[pid] = pymecari.Analyzer(MODEL)
    return found


def cache_tag() -> str:
    """What the results depend on besides the texts (for the ``datasets`` cache)."""
    import pymecari  # noqa: PLC0415
    from pymecari.models import resolve_model  # noqa: PLC0415

    return f"pymecari {pymecari.__version__} {MODEL} {resolve_model(MODEL).sha256}"


def add_readings(
    batch: dict[str, list[Any]], num_threads: int | None = None, tag: str = ""
) -> dict[str, list[Any]]:
    """``Dataset.map(batched=True)`` function: one native batch call per batch."""
    del tag  # only for the fingerprint of map()
    results = analyzer().analyze_batch(batch["text"], num_threads=num_threads)
    return {
        "pron": [r.pron for r in results],
        "accent_prons": [[p.pron for p in r.accent_phrases] for r in results],
        "accent_types": [[p.accent_type for p in r.accent_phrases] for r in results],
        "phonemes": [" ".join(to_phonemes(r)) for r in results],
    }


def add_pron(
    batch: dict[str, list[Any]], num_threads: int | None = None, tag: str = ""
) -> dict[str, list[Any]]:
    """Like :func:`add_readings`, only ``pron`` (``reading_batch``; no full results)."""
    del tag
    return {"pron": analyzer().reading_batch(batch["text"], num_threads=num_threads)}


def add_profile(batch: dict[str, list[Any]]) -> dict[str, list[str]]:
    """Add a reviewed-profile preview in a separate column on 0.6 builds."""
    from pymecari.profiles import profile  # noqa: PLC0415

    texts = batch["text"]
    rules = profile(texts)
    return {"profile_pron": [analyzer().analyze_with(t, dictionary=rules).pron for t in texts]}


def main() -> None:
    from datasets import Dataset  # noqa: PLC0415  (optional dependency)

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file", nargs="?", type=Path)
    ap.add_argument("--num-proc", type=int, default=1)
    ap.add_argument("--batch-size", type=int, default=1000)
    ap.add_argument("--pron-only", action="store_true", help="add only pron (faster)")
    ap.add_argument("--out", type=Path, help="write the result as Parquet")
    args = ap.parse_args()

    if args.file:
        lines = args.file.read_text(encoding="utf-8").splitlines()
        texts = [line for line in lines if line.strip()]
    else:
        texts = SAMPLES
    ds = Dataset.from_dict({"text": texts})

    # Download / decompress once in the parent, without creating an engine.
    import pymecari  # noqa: PLC0415 - keep imports out of the transform's globals
    from pymecari.models import ensure_model_bin  # noqa: PLC0415

    pymecari.download_model(MODEL)
    ensure_model_bin(MODEL)

    threads = max(1, (os.cpu_count() or 1) // args.num_proc)
    ds = ds.map(
        add_pron if args.pron_only else add_readings,
        batched=True,
        batch_size=args.batch_size,
        num_proc=args.num_proc if args.num_proc > 1 else None,
        fn_kwargs={"num_threads": threads, "tag": cache_tag()},
    )
    print(ds)
    for row in ds.select(range(min(3, len(ds)))):
        if args.pron_only:
            print(row["text"], row["pron"])
        else:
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
