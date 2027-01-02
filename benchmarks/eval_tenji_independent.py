"""Compare Tenji's model-free kana conversion with libkuraji's public vectors.

The fixture is downloaded only when this benchmark is run.  It is not copied
into the repository because it is a test corpus maintained by libkuraji.  The
fixture contains expected braille strings recorded by libkuraji's BSD-3-Clause
test suite.  The benchmark reports exact matches separately from a comparison
that normalizes ordinary and braille blank cells.  Different handling of
foreign text, spacing, and punctuation is expected between the two engines and
is reported as a semantic difference, not silently counted as an error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

from pymecari.tenji import kana_to_tenji

FIXTURE_URL = (
    "https://raw.githubusercontent.com/nishimotz/libkuraji/"
    "c444a383c04c5fd3cb1130089588571de9644c55/tests/harness.json"
)
FIXTURE_SHA256 = "a44a8024c8ab38e11d90e7fd6606a5a1f0805c010fe076d6accbdd3dcae42a9b"
FIXTURE_LICENSE = "BSD-3-Clause"
MAX_EXAMPLES = 12


def fetch_fixture(path: Path) -> Path:
    """Download and hash-check the pinned fixture into ``path``."""

    if not path.exists():
        request = urllib.request.Request(
            FIXTURE_URL,
            headers={"User-Agent": "pymecari-tenji-benchmark/0.7.0"},
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(urllib.request.urlopen(request, timeout=30).read())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != FIXTURE_SHA256:
        raise ValueError(f"unexpected libkuraji fixture hash: {digest}")
    return path


def _records(path: Path) -> list[dict[str, str]]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [
        row
        for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("input"), str)
        and isinstance(row.get("output"), str)
    ]


def _normalize_blanks(value: str) -> str:
    return value.replace("\u2800", " ")


def evaluate(path: Path) -> dict[str, Any]:
    rows = _records(path)
    exact = 0
    blank_normalized = 0
    mismatch_categories: Counter[str] = Counter()
    examples: list[dict[str, str]] = []
    for row in rows:
        actual = kana_to_tenji(row["input"]).output
        if actual == row["output"]:
            exact += 1
            continue
        if _normalize_blanks(actual) == _normalize_blanks(row["output"]):
            blank_normalized += 1
        if re.search(r"[A-Za-z]", row["input"]):
            mismatch_categories["latin_or_url_rules"] += 1
        elif " " in row["input"] or "\u3000" in row["input"]:
            mismatch_categories["spacing"] += 1
        elif any(mark in row["input"] for mark in "[](){}"):
            mismatch_categories["punctuation"] += 1
        else:
            mismatch_categories["kana_or_numeric_rules"] += 1
        if len(examples) < MAX_EXAMPLES:
            examples.append({"input": row["input"], "expected": row["output"], "actual": actual})
    return {
        "fixture_url": FIXTURE_URL,
        "fixture_sha256": FIXTURE_SHA256,
        "fixture_license": FIXTURE_LICENSE,
        "records": len(rows),
        "exact_matches": exact,
        "blank_normalized_matches": blank_normalized,
        "mismatches": len(rows) - exact,
        "mismatch_categories": dict(mismatch_categories),
        "examples": examples,
        "interpretation": (
            "libkuraji and pymecari use different spacing and foreign-text "
            "rules. Exact matching is a compatibility signal, not an overall "
            "quality score for either engine."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    # Windows' legacy console code page cannot represent braille cells.
    # Keep the JSON output reproducible when the benchmark is run directly.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    path = args.fixture or Path(".cache/libkuraji/harness.json")
    result = evaluate(fetch_fixture(path))
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
