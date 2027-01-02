"""Reproducible, synthetic training exercise for the optional training kit.

This benchmark deliberately generates its own kana-only examples.  It does not
use the release/challenge labels, and every split is generated from a disjoint
index range.  Generation is useful on any platform; ``--run`` is intended for
the Linux/WSL training kit and records timing, peak memory, candidate reload,
quantization and optional continuation probes in ``exercise_report.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

KATAKANA = "アイウエオカキクケコサシスセソタチツテトナニヌネノ"
HIRAGANA = "あいうえおかきくけこさしすせそたちつてとなにぬねの"
SIZES = (100, 1_000, 10_000)
GENERATOR_VERSION = "pymecari-synthetic-training-v2"


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _tree_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def _rss_kib() -> int | None:
    """Return the current process high-water RSS where the platform exposes it."""

    try:
        import resource  # noqa: PLC0415  # type: ignore[import-not-found]

        value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        # Linux reports KiB; macOS reports bytes.
        return value if sys.platform != "darwin" else value // 1024
    except (ImportError, OSError, ValueError):
        return None


def _encode(index: int) -> str:
    """Encode an integer as a unique five-kana synthetic surface."""

    digits: list[str] = []
    base = len(KATAKANA)
    for _ in range(5):
        index, remainder = divmod(index, base)
        digits.append(KATAKANA[remainder])
    return "".join(reversed(digits))


def _row(index: int, *, accent: bool = False, seed: int = 707) -> dict[str, Any]:
    # The word is generated, not copied from any evaluation/challenge corpus.
    surface = _encode(seed * 100_000 + index)
    pron = "".join(HIRAGANA[KATAKANA.index(char)] for char in surface)
    prefix = "合成文"
    text = f"{prefix}{surface}です。"
    row: dict[str, Any] = {
        "id": f"synthetic-{seed}-{index}",
        "text": text,
        "start": len(prefix),
        "end": len(prefix) + len(surface),
        "surface": surface,
        "pron": pron,
        "approved": True,
        "reason": "deterministic synthetic exercise mapping",
    }
    if accent:
        row["accent_type"] = 1
    return row


def _split_counts(size: int) -> tuple[int, int, int]:
    train = max(1, size * 8 // 10)
    dev = max(1, size // 10)
    holdout = size - train - dev
    if holdout < 1:
        raise ValueError("size must leave at least one holdout example")
    return train, dev, holdout


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def _generate(output: Path, size: int, seed: int) -> dict[str, Any]:
    train_count, dev_count, holdout_count = _split_counts(size)
    data = output / "data"
    data.mkdir(parents=True, exist_ok=True)
    # Ranges are intentionally disjoint, including continuation and pitch probes.
    train = [_row(i, seed=seed) for i in range(train_count)]
    dev = [_row(100_000 + i, seed=seed) for i in range(dev_count)]
    holdout = [_row(200_000 + i, seed=seed) for i in range(holdout_count)]
    continuation_train = [_row(300_000 + i, seed=seed) for i in range(max(10, dev_count))]
    continuation_dev = [_row(400_000 + i, seed=seed) for i in range(max(5, dev_count // 2))]
    pitch_train = [_row(500_000 + i, accent=True, seed=seed) for i in range(max(10, dev_count))]
    pitch_dev = [_row(600_000 + i, accent=True, seed=seed) for i in range(max(5, dev_count // 2))]
    files: dict[str, Path] = {}
    for name, rows in {
        "train": train,
        "dev": dev,
        "holdout": holdout,
        "continuation_train": continuation_train,
        "continuation_dev": continuation_dev,
        "pitch_train": pitch_train,
        "pitch_dev": pitch_dev,
    }.items():
        path = data / f"{name}.jsonl"
        _write_jsonl(path, rows)
        files[name] = path
    # Keep this inference-only rule out of the trainer. It uses a holdout label
    # only to check the explicit override after scoring.
    training_entry = _row(700_000, seed=seed)
    files["training_dictionary"] = data / "training_dictionary.tsv"
    files["training_dictionary"].write_text(
        f"{training_entry['surface']}\t{training_entry['pron']}\n", encoding="utf-8", newline="\n"
    )
    dictionary_path = data / "independent_dictionary.tsv"
    dictionary_path.write_text(
        f"{holdout[0]['surface']}\t{holdout[0]['pron']}\n", encoding="utf-8", newline="\n"
    )
    files["independent_dictionary"] = dictionary_path

    metadata = {
        "format": GENERATOR_VERSION,
        "seed": seed,
        "requested_size": size,
        "counts": {"train": train_count, "dev": dev_count, "holdout": holdout_count},
        "disjoint_index_ranges": {
            "train": [0, train_count],
            "dev": [100_000, 100_000 + dev_count],
            "holdout": [200_000, 200_000 + holdout_count],
            "continuation": [300_000, 300_000 + len(continuation_train)],
            "pitch": [500_000, 500_000 + len(pitch_train)],
        },
        "files": {name: str(path.relative_to(output)) for name, path in files.items()},
        "file_sha256": {name: _hash(path) for name, path in files.items()},
        "challenge_labels_used": False,
    }
    (output / "exercise_inputs.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def _write_pitch_corpus(output: Path) -> tuple[Path, Path]:
    """Convert the independent pitch JSONL files using the package corpus encoder."""

    from pymecari import _training  # noqa: PLC0415

    data = output / "data"
    paths: list[Path] = []
    for name in ("pitch_train", "pitch_dev"):
        source = data / f"{name}.jsonl"
        rows = _training._load(source, set(), set(), allow_accent=True)
        path = data / f"{name}.mcorpus"
        path.write_bytes(_training._corpus(rows))
        paths.append(path)
    return paths[0], paths[1]


def _command(args: argparse.Namespace, output: Path, stage: str) -> list[str]:
    data = output / "data"
    train_name, dev_name = (
        ("train", "dev") if stage == "base" else (f"{stage}_train", f"{stage}_dev")
    )
    command = [
        sys.executable,
        "-m",
        "pymecari",
        "train",
        "--model",
        args.model,
        "--train",
        str(data / f"{train_name}.jsonl"),
        "--dev",
        str(data / f"{dev_name}.jsonl"),
        "--holdout",
        str(data / "holdout.jsonl"),
        "--tools",
        str(Path(args.kit).resolve()),
        "--output",
        str(output / stage),
        "--keep-unquantized",
        "--offline",
        "--epochs",
        str(args.epochs),
    ]
    if stage == "base":
        command.extend(("--user-dictionary", str(data / "training_dictionary.tsv")))
    if stage == "continuation":
        # The trainer needs the mutable float model, not the fixed8 inference
        # artifact.  Keep the quantized candidate for reload/evaluation only.
        command.extend(("--initial-model", str(output / "base" / "unquantized.bin")))
    if stage == "pitch":
        command.extend(
            (
                "--initial-model",
                str(output / "base" / "unquantized.bin"),
                "--train-accent",
                "--no-train-best-path",
                "--accent-only-train",
                str(output / "data" / "pitch_train.mcorpus"),
                "--accent-only-dev",
                str(output / "data" / "pitch_dev.mcorpus"),
            )
        )
    return command


def _run_stage(command: list[str], output: Path, name: str) -> dict[str, Any]:
    started = time.perf_counter()
    stdout_path, stderr_path = output / f"{name}.stdout.log", output / f"{name}.stderr.log"
    timing_path = output / f"{name}.time.log"
    timed_command = command
    if shutil.which("/usr/bin/time"):
        timed_command = ["/usr/bin/time", "-v", "-o", str(timing_path), *command]
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        completed = subprocess.run(timed_command, stdout=stdout, stderr=stderr, check=False)
    peak_rss = None
    if timing_path.exists():
        match = re.search(
            r"Maximum resident set size \(kbytes\):\s*(\d+)",
            timing_path.read_text(encoding="utf-8", errors="replace"),
        )
        if match:
            peak_rss = int(match.group(1))
    result = {
        "name": name,
        "returncode": completed.returncode,
        "seconds": round(time.perf_counter() - started, 3),
        "child_peak_rss_kib": peak_rss,
        "command": command,
        "stdout_log": stdout_path.name,
        "stderr_log": stderr_path.name,
    }
    if completed.returncode:
        raise RuntimeError(
            f"{name} failed with exit code {completed.returncode}; see {stderr_path}"
        )
    return result


def _reload_probe(
    candidate: Path, rows_path: Path, dictionary_path: Path, model: str
) -> dict[str, Any]:
    from pymecari import Analyzer, UserDictionary  # noqa: PLC0415

    rows = [json.loads(line) for line in rows_path.read_text(encoding="utf-8").splitlines()]
    dictionary = UserDictionary.load(dictionary_path, duplicate="error")
    before = _rss_kib()
    with Analyzer(model, model_path=candidate, offline=True) as analyzer:
        samples = [analyzer.analyze(row["text"]) for row in rows[:3]]
        output = [sample.pron for sample in samples]
        dictionary_sample = analyzer.analyze_with(rows[0]["text"], dictionary=dictionary).pron
    after = _rss_kib()
    return {
        "reloaded": True,
        "sample_count": len(output),
        "sample_pronunciations": output,
        "independent_dictionary_reloaded": True,
        "dictionary_sample_pronunciation": dictionary_sample,
        "rss_kib_delta": None if before is None or after is None else max(0, after - before),
    }


def _execute(args: argparse.Namespace, output: Path, metadata: dict[str, Any]) -> dict[str, Any]:
    if not args.kit:
        raise ValueError("--run requires --kit PATH")
    if args.model != "prons_pitch" and args.probe_pitch_only:
        raise ValueError("--probe-pitch-only requires --model prons_pitch")
    report: dict[str, Any] = {
        "format": "pymecari-training-exercise-v1",
        "generator": metadata,
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "controls": {
            "train_count": metadata["counts"]["train"],
            "dev_count": metadata["counts"]["dev"],
            "holdout_count": metadata["counts"]["holdout"],
            "holdout_disjoint": True,
        },
        "quantization": {"requested": True, "keep_unquantized": True},
        "stages": [],
    }
    base = _run_stage(_command(args, output, "base"), output, "base")
    report["stages"].append(base)
    candidate = output / "base" / "candidate.bin"
    report["candidate"] = {
        "path": str(candidate),
        "sha256": _hash(candidate),
        "unquantized_sha256": _hash(output / "base" / "unquantized.bin"),
    }
    base_report_path = output / "base" / "report.json"
    if base_report_path.exists():
        base_report = json.loads(base_report_path.read_text(encoding="utf-8"))
        if base_report["inputs"]["user_dictionary"] != _hash(
            output / "data" / "training_dictionary.tsv"
        ):
            raise ValueError("the trainer did not record the independent dictionary")
        report["controls"].update(
            {
                "dev_changed_count": len(base_report.get("changed_ids", [])),
                "holdout_scored_count": len(base_report.get("holdout_scores", {})),
            }
        )
        report["quantization"].update(
            {
                "changed_count": len(base_report.get("quantization_changed_ids", [])),
                "phrase_changed_count": len(base_report.get("quantization_phrase_changed_ids", [])),
            }
        )
    report["reload"] = _reload_probe(
        candidate,
        output / "data" / "holdout.jsonl",
        output / "data" / "independent_dictionary.tsv",
        args.model,
    )
    if args.probe_continuation:
        report["stages"].append(
            _run_stage(_command(args, output, "continuation"), output, "continuation")
        )
        report["continuation"] = {
            "candidate_sha256": _hash(output / "continuation" / "candidate.bin")
        }
    if args.probe_pitch_only:
        _write_pitch_corpus(output)
        report["stages"].append(_run_stage(_command(args, output, "pitch"), output, "pitch"))
        report["pitch_only"] = {"candidate_sha256": _hash(output / "pitch" / "candidate.bin")}
    report["storage"] = {"output_tree_bytes": _tree_bytes(output)}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, choices=SIZES, default=100)
    parser.add_argument("--seed", type=int, default=707)
    parser.add_argument("--output", type=Path, default=Path(".cache/training-exercise"))
    parser.add_argument("--run", action="store_true", help="run the external Linux training kit")
    parser.add_argument("--kit", type=Path, help="training kit directory (required with --run)")
    parser.add_argument(
        "--model",
        choices=("prons_pitch", "prons", "readings_pitch", "readings"),
        default="prons_pitch",
    )
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--probe-continuation", action="store_true")
    parser.add_argument("--probe-pitch-only", action="store_true")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    metadata = _generate(output, args.size, args.seed)
    report: dict[str, Any] = {
        "format": "pymecari-training-exercise-v1",
        "generator": metadata,
        "run": False,
        "stages": [],
    }
    if args.run:
        report = _execute(args, output, metadata)
        report["run"] = True
    report["report_sha256_inputs"] = _hash(output / "exercise_inputs.json")
    (output / "exercise_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
