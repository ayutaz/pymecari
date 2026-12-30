"""Import explicitly approved corrections into a new context dictionary.

See docs/DATASET_PREPROCESSING.md. Run review_readings.py on the result
before reprocessing a corpus. Neither example needs a model; the reusable
implementation is in :mod:`pymecari.review`.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pymecari.review import Row, apply, build, correction, read_rows

run = apply
apply_corrections = apply

__all__ = [
    "Row",
    "apply",
    "apply_corrections",
    "build",
    "correction",
    "main",
    "read_rows",
    "run",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "history", "before", "dest"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        run(args.source, args.history, args.before, args.dest)
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
