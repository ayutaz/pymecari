"""Run the optional Phase 12 large-input workload.

This is intentionally opt-in because the default 10-million-line workload can
take hours on a shared runner.  The script composes the existing benchmark
programs, keeps their JSON reports, and does not make any claim about accuracy.

Example::

    python benchmarks/phase12_load.py --rows 10000000 --out benchmarks/results/phase12

The input is generated from the repository-owned deterministic corpus generator.
Each line receives a unique suffix so a 10-million-line run does not silently
turn into a repeated-corpus test. The resulting corpus is kept in the output
directory while the benchmark runs so its digest is part of the evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_corpus import CORPUS_VERSION, generate  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(command: list[str], *, cwd: Path) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", choices=["all", "stream", "0x24", "4x6"], default="all")
    parser.add_argument("--rows", type=int, default=10_000_000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--soak-seconds", type=int, default=0)
    parser.add_argument("--sample-interval", type=float, default=0.5)
    parser.add_argument(
        "--layouts",
        default="0x24,4x6",
        help="preprocess worker layouts, for example 0x24,4x6",
    )
    args = parser.parse_args()
    if args.part in {"0x24", "4x6"}:
        args.layouts = args.part
        if args.soak_seconds:
            parser.error("soak requires the stream or all part")
    if args.rows < 1 or args.rows > 50_000_000:
        parser.error("--rows must be between 1 and 50000000")
    if args.soak_seconds < 0 or args.soak_seconds > 86_400:
        parser.error("--soak-seconds must be between 0 and 86400")
    args.out.mkdir(parents=True, exist_ok=True)
    corpus = args.out / f"synth-{args.rows}.txt"
    soak_corpus = args.out / "soak-sample-2000.txt"
    with corpus.open("w", encoding="utf-8", newline="\n") as stream, soak_corpus.open(
        "w", encoding="utf-8", newline="\n"
    ) as sample:
        for index, text in enumerate(generate(args.rows, args.seed)):
            # The suffix is intentionally visible in the input and guarantees
            # uniqueness without keeping a 10-million-item set in memory.
            line = f"{text} phase12-{index:08d}"
            stream.write(line + "\n")
            if index < 2_000:
                sample.write(line + "\n")
    sample_rows = min(args.rows, 2_000)
    manifest = {
        "rows": args.rows,
        "part": args.part,
        "seed": args.seed,
        "corpus_version": CORPUS_VERSION,
        "unique_suffix": "phase12-{zero_padded_index}",
        "corpus": corpus.name,
        "corpus_sha256": _sha256(corpus),
        "soak_corpus": soak_corpus.name,
        "soak_rows": sample_rows,
        "reports": {},
    }
    (args.out / "phase12-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if args.part in {"all", "stream"}:
        scale = args.out / "scale.json"
        _run(
            [
                sys.executable,
                "benchmarks/bench_scale.py",
                "--input",
                str(corpus),
                "--model",
                "prons_pitch",
                "--threads",
                "8",
                "--chunk",
                "1024",
                "--api",
                "iter",
                "--io",
                "stream",
                "--output",
                os.devnull,
                "--sample-interval",
                str(args.sample_interval),
                "--out",
                str(scale),
            ],
            cwd=ROOT,
        )
        if json.loads(scale.read_text(encoding="utf-8"))["texts"] != args.rows:
            raise RuntimeError("Phase 12 scale input row count mismatch")
        manifest["reports"]["scale"] = scale.name

        sample_scale = args.out / "scale-sample.json"
        sample_output = args.out / "scale-sample-output.jsonl"
        _run(
            [
                sys.executable,
                "benchmarks/bench_scale.py",
                "--input",
                str(soak_corpus),
                "--model",
                "prons_pitch",
                "--threads",
                "2",
                "--chunk",
                "128",
                "--api",
                "iter",
                "--io",
                "stream",
                "--output",
                str(sample_output),
                "--sample-interval",
                str(args.sample_interval),
                "--out",
                str(sample_scale),
            ],
            cwd=ROOT,
        )
        with sample_output.open(encoding="utf-8") as output_stream:
            sample_output_rows = sum(1 for _ in output_stream)
        if sample_output_rows != sample_rows:
            raise RuntimeError("Phase 12 sample output row count mismatch")
        manifest["reports"]["scale_sample"] = sample_scale.name
        manifest["sample_output"] = {
            "path": sample_output.name,
            "rows": sample_output_rows,
            "sha256": _sha256(sample_output),
        }

    if args.part != "stream":
        workers = args.out / "preprocess-workers.json"
        _run(
            [
                sys.executable,
                "benchmarks/bench_preprocess_workers.py",
                "--corpus",
                str(corpus),
                "--layouts",
                args.layouts,
                "--fields",
                "pron,accent",
                "--repeat",
                "1",
                "--out",
                str(workers),
            ],
            cwd=ROOT,
        )
        runs = json.loads(workers.read_text(encoding="utf-8"))["runs"]
        if len(runs) != len(args.layouts.split(",")) or any(r["records"] != args.rows for r in runs):
            raise RuntimeError("Phase 12 worker output row count mismatch")
        manifest["reports"]["preprocess_workers"] = workers.name
        manifest["preprocess_fields"] = "pron,accent"

    if args.soak_seconds:
        soak = args.out / "soak.jsonl"
        _run(
            [
                sys.executable,
                "benchmarks/soak.py",
                str(args.soak_seconds),
                str(soak_corpus),
                str(soak),
            ],
            cwd=ROOT,
        )
        manifest["reports"]["soak"] = soak.name

    (args.out / "phase12-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
