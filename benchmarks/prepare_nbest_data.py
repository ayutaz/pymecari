"""Build local, disjoint N-best labels from pinned lawful references.

The generated JSONL contains sentence text, so it is intentionally written to
an operator-selected directory outside the repository by default.  The
committed manifest contains source hashes, counts and overlap results only.
No external download is performed.

The default pair uses the repository's self-authored ``hard_readings.tsv`` as
the calibration set and the locally acquired JVS nonpara-kana reference as the
holdout.  They are different source projects and have no normalized sentence
overlap in the pinned copies.  Use ``--check-only`` on a fresh Linux checkout
before generating files there.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

SCHEMA = "pymecari-nbest-dataset-v1"
DEFAULT_HARD = Path(__file__).parent / "data" / "hard_readings.tsv"
DEFAULT_JVS = (
    Path(__file__).parents[2]
    / "v060"
    / "evidence"
    / "CyberAgentAILab_jvs_nonpara_kana"
    / "jvs_nonpara_kana.csv"
)
_PUNCTUATION = re.compile(r"[\s、。,.!?！？・：:；;（）()「」『』【】\[\]{}<>…—–-]")


def source_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_text(text: str) -> str:
    return _PUNCTUATION.sub("", unicodedata.normalize("NFKC", text))


def load_hard(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(
            csv.DictReader((line for line in stream if not line.startswith("#")), delimiter="\t")
        )
    required = {"id", "category", "text", "pron"}
    if not rows or not required <= set(rows[0]):
        raise ValueError(f"{path}: expected hard_readings columns {sorted(required)}")
    return [
        {"id": row["id"], "category": row["category"], "text": row["text"], "target": row["pron"]}
        for row in rows
    ]


def load_jvs(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    required = {"base", "text", "kana"}
    if not rows or not required <= set(rows[0]):
        raise ValueError(f"{path}: expected JVS columns {sorted(required)}")
    return [{"id": row["base"], "text": row["text"], "target": row["kana"]} for row in rows]


def _unique(rows: list[dict[str, Any]], label: str) -> None:
    ids = [str(row["id"]) for row in rows]
    texts = [normalized_text(str(row["text"])) for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{label}: duplicate IDs")
    if len(set(texts)) != len(texts):
        raise ValueError(f"{label}: duplicate normalized texts")


def _dedupe(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Keep the first source row for each normalized sentence."""
    kept: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates = 0
    for row in rows:
        key = normalized_text(str(row["text"]))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        kept.append(row)
    return kept, duplicates


def build(hard: Path, jvs: Path) -> dict[str, Any]:
    calibration = load_hard(hard)
    test = load_jvs(jvs)
    calibration, calibration_duplicates = _dedupe(calibration)
    test, test_duplicates = _dedupe(test)
    _unique(calibration, "calibration")
    _unique(test, "test")
    overlap = sorted(
        normalized_text(row["text"])
        for row in calibration
        if normalized_text(row["text"]) in {normalized_text(item["text"]) for item in test}
    )
    if overlap:
        raise ValueError(f"calibration/test overlap: {len(overlap)} normalized texts")
    return {
        "schema": SCHEMA,
        "calibration": {
            "source_name": hard.name,
            "sha256": source_hash(hard),
            "source_rows": len(load_hard(hard)),
            "rows": len(calibration),
            "deduplicated_rows": calibration_duplicates,
        },
        "test": {
            "source_name": jvs.name,
            "sha256": source_hash(jvs),
            "source_rows": len(load_jvs(jvs)),
            "rows": len(test),
            "deduplicated_rows": test_duplicates,
        },
        "normalized_text_overlap": 0,
        "calibration_rows": calibration,
        "test_rows": test,
    }


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hard", type=Path, default=DEFAULT_HARD)
    parser.add_argument("--jvs", type=Path, default=DEFAULT_JVS)
    parser.add_argument(
        "--out-dir", type=Path, required=True, help="directory outside Git for generated JSONL"
    )
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if not args.hard.is_file() or not args.jvs.is_file():
        parser.error("both --hard and --jvs must point to local reference files")
    report = build(args.hard, args.jvs)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        key: value for key, value in report.items() if key not in {"calibration_rows", "test_rows"}
    }
    (args.out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not args.check_only:
        write_jsonl(args.out_dir / "calibration.jsonl", report["calibration_rows"])
        write_jsonl(args.out_dir / "test.jsonl", report["test_rows"])
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
