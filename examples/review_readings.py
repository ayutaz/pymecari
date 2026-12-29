"""Preview a context dictionary update and select rows to reprocess.

    python examples/review_readings.py input.jsonl before.context.json after.context.json \
        --report decisions.jsonl --changed changed.jsonl

Input rows need unique string IDs and text. Use JSONL or Parquet (.parquet)
for each tabular file. See docs/DATASET_PREPROCESSING.md for the workflow.
This example compares dictionary rules, not model versions. It never loads a model.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pymecari import ContextDictionary, ContextMatch

Row = dict[str, Any]


def unique_fields(items: list[tuple[str, Any]]) -> Row:
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("duplicate JSON field")
    return fields


def read_rows(path: Path, *, all_columns: bool = False) -> Iterator[Row]:
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq  # noqa: PLC0415 - optional Parquet support

        with pq.ParquetFile(path) as source:
            columns = None if all_columns else ["id", "text"]
            if len(set(source.schema_arrow.names)) != len(source.schema_arrow.names):
                raise ValueError("duplicate Parquet field")
            for batch in source.iter_batches(columns=columns):
                yield from batch.to_pylist()
    else:
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                yield json.loads(line, object_pairs_hook=unique_fields)


def decisions(matches: list[ContextMatch]) -> str:
    # JSON inside one column gives both formats the same representation,
    # including an empty list, missing accent types and conflicting rules.
    return json.dumps([asdict(m) for m in matches], ensure_ascii=False, sort_keys=True)


def review(rows: Iterable[Row], old: ContextDictionary, new: ContextDictionary) -> Iterator[Row]:
    seen: set[str] = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise ValueError(f"row {index}: expected an object with string text")
        key, text = row.get("id"), row["text"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError(f"row {index}: id must be a unique non-empty string")
        seen.add(key)
        before, after = old.explain(text), new.explain(text)
        if before == after and not any(m.override is None for m in after):
            continue
        old_spans = [m.override for m in before if m.override is not None]
        new_spans = [m.override for m in after if m.override is not None]
        yield {
            "id": key,
            "text": text,
            "reprocess": old_spans != new_spans,
            "conflict": any(m.override is None for m in after),
            "before": decisions(before),
            "after": decisions(after),
        }


@contextmanager
def output(path: Path, *, report: bool) -> Iterator[Any]:
    """Stream records to a private staging file."""
    if path.suffix.lower() == ".parquet":
        import pyarrow as pa  # noqa: PLC0415 - optional Parquet support
        import pyarrow.parquet as pq  # noqa: PLC0415 - optional Parquet support

        fields = [("id", pa.string()), ("text", pa.string())]
        if report:
            fields.extend(
                [
                    ("reprocess", pa.bool_()),
                    ("conflict", pa.bool_()),
                    ("before", pa.string()),
                    ("after", pa.string()),
                ]
            )
        schema = pa.schema(fields)
        pending: list[Row] = []
        with pq.ParquetWriter(path, schema) as writer:

            def append(record: Row) -> None:
                pending.append(record)
                if len(pending) >= 1024:
                    writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                    pending.clear()

            yield append
            if pending:
                writer.write_table(pa.Table.from_pylist(pending, schema=schema))
    else:
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            yield lambda row: stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def run(source: Path, before: Path, after: Path, report: Path, changed: Path) -> None:
    """Write decisions and changed input rows. Both destinations must be new files."""
    for path in (source, report, changed):
        if path.suffix.lower() not in {".jsonl", ".parquet"}:
            raise ValueError(f"expected a .jsonl or .parquet path: {path}")
    if report.resolve() == changed.resolve():
        raise ValueError("choose distinct report and changed paths")
    for path in (report, changed):
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
    old, new = ContextDictionary.load(before), ContextDictionary.load(after)
    with (
        tempfile.TemporaryDirectory(dir=report.parent) as a,
        tempfile.TemporaryDirectory(dir=changed.parent) as b,
    ):
        staged_report = Path(a) / report.name
        staged_input = Path(b) / changed.name
        with (
            output(staged_report, report=True) as write_report,
            output(staged_input, report=False) as write_input,
        ):
            for row in review(read_rows(source), old, new):
                write_report(row)
                if row["reprocess"]:
                    write_input({"id": row["id"], "text": row["text"]})
        # A hard link also refuses destinations created while streaming.
        os.link(staged_report, report)
        try:
            os.link(staged_input, changed)
        except OSError:
            if report.exists() and report.samefile(staged_report):
                report.unlink()
            raise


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
