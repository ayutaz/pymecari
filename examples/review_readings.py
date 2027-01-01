"""Preview a context dictionary update and select rows to reprocess.

    python examples/review_readings.py input.jsonl before.context.json after.context.json \
        --report decisions.jsonl --changed changed.jsonl

The implementation lives in :mod:`pymecari.review` so applications can reuse
the same validation and atomic output behavior without importing an example.
Neither this command nor the library helper loads a model.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from pymecari.review import Row, decisions, output, read_rows, review, run

__all__ = ["Row", "decisions", "main", "os", "output", "read_rows", "review", "run"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--changed", required=True, type=Path)
    args = parser.parse_args()
    try:
        run(args.source, args.before, args.after, args.report, args.changed)
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
