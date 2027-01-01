"""Evaluate a Japanese G2P on SpeechFreq-Yomi without training on its data.

SpeechFreq-Yomi is an evaluation-only benchmark.  This command downloads no
data by default.  ``--download`` retrieves the pinned files into a directory
outside the repository, and every input is checked against its SHA-256 digest.
The target score below is a G2P-only proxy.  It uses the benchmark's supplied
context readings and does not claim to reproduce the audio/ASR score reported
by the benchmark authors.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import importlib.metadata
import json
import platform
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

try:
    from rapidfuzz.distance import Levenshtein
except ModuleNotFoundError:  # keep the evaluator usable in a minimal install
    class _SequenceMatcherEdits:
        @staticmethod
        def editops(reference: str, hypothesis: str) -> list[tuple[str, int, int]]:
            operations: list[tuple[str, int, int]] = []
            for tag, begin, end, target_begin, target_end in difflib.SequenceMatcher(
                None, reference, hypothesis, autojunk=False
            ).get_opcodes():
                if tag == "equal":
                    continue
                span = max(end - begin, target_end - target_begin)
                for offset in range(span):
                    source = begin + min(offset, max(end - begin - 1, 0))
                    target = target_begin + min(offset, max(target_end - target_begin - 1, 0))
                    operation = (
                        "insert"
                        if begin == end
                        else "delete"
                        if target_begin == target_end
                        else tag
                    )
                    operations.append((operation, source, target))
            return operations

    Levenshtein = _SequenceMatcherEdits()

try:
    import _common as C
except ModuleNotFoundError:  # importable as ``benchmarks.eval_speechfreq`` in tests
    from benchmarks import _common as C

DATASET_REVISION = "f21029db61e706988a1dfa13ed29bc8795670eee"
BASE_URL = (
    "https://huggingface.co/datasets/SakanaAI/speechfreq-yomi-bench/"
    "resolve/main/"
)
FILES = {
    "benchmark.jsonl": "bd7b755f5519cee69e13dd3b9e76ee7ecfbed048fc5d3ad0a26f188e9bedb3f0",
    "items.csv": "7c3b6776f2ac6c0f938199152d0934ceaa2b1dd1fb631d4ddb71555f8e4797e8",
    "LICENSE": "985b8b2f12883b0d68ad3022c054222adb09620813cc23bff1929591df5abdf4",
    "NOTICE.md": "c17327d5fe4dd70ab42923d4d72bfc00972f30ee843a092602aabc695f700fed",
    "attributions.tsv": "3b53b318e9895c6f450e60cbb22ef72ddc4c2f380610d7f307f3e4f02c0ab5e0",
}
EXPECTED_ROWS = 15150
EXPECTED_ITEMS = 5050
RARE_BIN_LIMIT = 10
UNSEEN_BIN = 100


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _checked(path: Path, name: str) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"missing SpeechFreq file: {path}")
    observed = _digest(path)
    if observed != FILES[name]:
        raise ValueError(f"unexpected SHA-256 for {name}: {observed}")
    return path


def download(data_dir: Path) -> dict[str, Any]:
    """Download the pinned evaluation files, retaining the license notices."""
    data_dir.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        destination = data_dir / name
        if not destination.exists():
            request = urllib.request.Request(
                BASE_URL + name,
                headers={"User-Agent": "pymecari-speechfreq-eval/0.7.0"},
            )
            with (
                urllib.request.urlopen(request, timeout=60) as source,
                destination.open("wb") as target,
            ):
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
        _checked(destination, name)
    manifest = {
        "dataset": "SakanaAI/speechfreq-yomi-bench",
        "revision": DATASET_REVISION,
        "files": {name: FILES[name] for name in FILES},
        "evaluation_only": True,
    }
    (data_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def load_rows(
    benchmark: Path, items: Path
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    rows = [json.loads(line) for line in benchmark.read_text(encoding="utf-8").splitlines() if line]
    metadata = {
        row["item_id"]: row
        for row in csv.DictReader(items.open(encoding="utf-8", newline=""))
    }
    if len(rows) != EXPECTED_ROWS or len(metadata) != EXPECTED_ITEMS:
        raise ValueError(f"unexpected SpeechFreq size: {len(rows)} rows, {len(metadata)} items")
    for row in rows:
        if row["text"][row["target_start"] : row["target_end"]] != row["surface"]:
            raise ValueError(f"target offsets do not match surface: {row['id']}")
        item_id, sentence = row["id"].rsplit("-s", 1)
        if item_id not in metadata or sentence not in {"1", "2", "3"}:
            raise ValueError(f"unknown SpeechFreq item: {row['id']}")
    return rows, metadata


def target_match(row: dict[str, Any], prediction: str) -> bool:
    """Return whether edits touch the target in the supplied context reference."""
    reference = C.kana_only(row["prefix_kana"] + row["reading"] + row["suffix_kana"])
    hypothesis = C.kana_only(prediction)
    begin = len(C.kana_only(row["prefix_kana"]))
    end = begin + len(C.kana_only(row["reading"]))
    for operation, position, _ in Levenshtein.editops(reference, hypothesis):
        if (begin < position < end) or (position == begin and operation != "insert"):
            return False
    return True


def predictions(texts: list[str], engine: str) -> tuple[list[str], str]:
    if engine == "pymecari":
        import pymecari  # noqa: PLC0415 - optional benchmark engine

        with pymecari.Analyzer("readings") as analyzer:
            return analyzer.reading_batch(texts, num_threads=2), pymecari.__version__
    if engine == "pyopenjtalk":
        import pyopenjtalk  # noqa: PLC0415 - optional benchmark engine

        return [pyopenjtalk.g2p(text, kana=True) for text in texts], importlib.metadata.version(
            "pyopenjtalk"
        )
    raise ValueError(f"unknown engine: {engine}")


def score(
    rows: list[dict[str, Any]], metadata: dict[str, dict[str, str]], values: list[str]
) -> dict[str, Any]:
    groups: dict[str, list[bool]] = defaultdict(list)
    for row, prediction in zip(rows, values, strict=True):
        item_id = row["id"].rsplit("-s", 1)[0]
        item = metadata[item_id]
        hit = target_match(row, prediction)
        groups["overall"].append(hit)
        groups[f"bin:{row['bin']}"] .append(hit)
        groups[f"targeted:{item['targeted']}"] .append(hit)
        groups[f"stratum:{item['stratum']}"] .append(hit)
        if int(row["bin"]) < RARE_BIN_LIMIT:
            groups["rare_bins_0_9"].append(hit)
        if int(row["bin"]) == UNSEEN_BIN:
            groups["unseen_bin_100"].append(hit)
    def summarize(values: list[bool]) -> dict[str, Any]:
        return {"correct": sum(values), "total": len(values), "accuracy": sum(values) / len(values)}
    return {name: summarize(values) for name, values in sorted(groups.items())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--engine", choices=("pymecari", "pyopenjtalk"), default="pymecari")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.download:
        download(args.data_dir)
    benchmark = _checked(args.data_dir / "benchmark.jsonl", "benchmark.jsonl")
    items = _checked(args.data_dir / "items.csv", "items.csv")
    rows, metadata = load_rows(benchmark, items)
    values, version = predictions([row["text"] for row in rows], args.engine)
    result = {
        "dataset": "SakanaAI/speechfreq-yomi-bench",
        "revision": DATASET_REVISION,
        "engine": args.engine,
        "engine_version": version,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "model": "readings" if args.engine == "pymecari" else None,
        "metric": (
            "G2P target-span proxy using supplied prefix/suffix kana; "
            "not the official audio/ASR metric"
        ),
        "score": score(rows, metadata, values),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["score"]["overall"], ensure_ascii=False))


if __name__ == "__main__":
    main()
