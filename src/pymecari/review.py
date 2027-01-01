"""Review and reuse context-dependent pronunciation corrections.

The helpers in this module deliberately compare :class:`ContextDictionary`
decisions only.  They do not load a model and never infer that a changed rule
is an error.  A changed decision is a review candidate, while a conflict is
reported for human inspection and is never selected for reprocessing.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from itertools import pairwise
from pathlib import Path
from typing import Any

from ._context import ContextDictionary, ContextMatch, ContextRule
from ._quality import span_pron
from .analyzer import Analyzer
from .phonemes import split_moras
from .types import AnalysisResult, ReadingOverride

Row = dict[str, Any]
_PARQUET_BATCH_ROWS = 1024

__all__ = [
    "Row",
    "apply",
    "apply_corrections",
    "build",
    "correction",
    "decisions",
    "output",
    "read_rows",
    "review",
    "review_file",
    "run",
    "scan",
]


def _unique_fields(items: list[tuple[str, Any]]) -> Row:
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("duplicate JSON field")
    return fields


def read_rows(path: str | Path, *, all_columns: bool = False) -> Iterator[Row]:
    """Read review rows from JSONL or Parquet.

    JSONL duplicate keys are rejected. Parquet duplicate field names are also
    rejected before rows are yielded. The iterator keeps the source file open
    only for the duration of iteration.
    """

    source = Path(path)
    if source.suffix.lower() == ".parquet":
        try:
            import pyarrow.parquet as pq  # noqa: PLC0415
        except ImportError as exc:
            raise ImportError("Parquet review input needs pyarrow") from exc
        with pq.ParquetFile(source) as stream:
            names = stream.schema_arrow.names
            if len(set(names)) != len(names):
                raise ValueError("duplicate Parquet field")
            columns = None if all_columns else ["id", "text"]
            for batch in stream.iter_batches(columns=columns):
                yield from batch.to_pylist()
        return
    with source.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line, object_pairs_hook=_unique_fields)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{source}:{line_number}: invalid JSONL: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{source}:{line_number}: expected a JSON object")
            yield row


def decisions(matches: Iterable[ContextMatch]) -> str:
    """Serialize rule evidence, including unresolved conflicts, as JSON."""

    return json.dumps(
        [asdict(match) for match in matches],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _valid_row(row: Row, number: int, seen: set[str]) -> tuple[str, str]:
    if not isinstance(row, dict) or not isinstance(row.get("text"), str):
        raise ValueError(f"row {number}: expected an object with string text")
    key, text = row.get("id"), row["text"]
    if not isinstance(key, str) or not key or key in seen:
        raise ValueError(f"row {number}: expected a unique string id (non-empty)")
    seen.add(key)
    return key, text


def review(rows: Iterable[Row], old: ContextDictionary, new: ContextDictionary) -> Iterator[Row]:
    """Yield changed or conflicting rows with before/after rule evidence.

    ``reprocess`` is true only when resolved, non-overlapping overrides differ.
    A conflict is still emitted for review, but is never selected for automatic
    reprocessing. No claim about pronunciation correctness is made here.
    """

    seen: set[str] = set()
    for number, row in enumerate(rows, 1):
        key, text = _valid_row(row, number, seen)
        before, after = old.explain(text), new.explain(text)
        conflict = any(match.override is None for match in after)
        if before == after and not conflict:
            continue
        old_spans = [match.override for match in before if match.override is not None]
        new_spans = [match.override for match in after if match.override is not None]
        yield {
            "id": key,
            "text": text,
            "reprocess": old_spans != new_spans and not conflict,
            "conflict": conflict,
            "before": decisions(before),
            "after": decisions(after),
        }


@contextmanager
def output(path: str | Path, *, report: bool) -> Iterator[Any]:
    """Open a JSONL or Parquet review output writer."""

    dest = Path(path)
    if dest.suffix.lower() == ".parquet":
        try:
            import pyarrow as pa  # noqa: PLC0415
            import pyarrow.parquet as pq  # noqa: PLC0415
        except ImportError as exc:
            raise ImportError("Parquet review output needs pyarrow") from exc
        fields = [("id", pa.string()), ("text", pa.string())]
        if report:
            fields += [
                ("reprocess", pa.bool_()),
                ("conflict", pa.bool_()),
                ("before", pa.string()),
                ("after", pa.string()),
            ]
        schema = pa.schema(fields)
        pending: list[Row] = []
        with pq.ParquetWriter(dest, schema) as writer:

            def append(row: Row) -> None:
                pending.append(row)
                if len(pending) >= _PARQUET_BATCH_ROWS:
                    writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                    pending.clear()

            yield append
            if pending:
                writer.write_table(pa.Table.from_pylist(pending, schema=schema))
        return
    with dest.open("w", encoding="utf-8", newline="\n") as stream:
        yield lambda row: stream.write(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        )


def review_file(
    source: str | Path,
    before: str | Path,
    after: str | Path,
    report: str | Path,
    changed: str | Path,
) -> None:
    """Write an evidence report and changed-row subset to new destinations."""

    source_path, report_path, changed_path = map(Path, (source, report, changed))
    for path in (source_path, report_path, changed_path):
        if path.suffix.lower() not in {".jsonl", ".parquet"}:
            raise ValueError(f"expected a .jsonl or .parquet path: {path}")
    if report_path.resolve() == changed_path.resolve():
        raise ValueError("choose distinct report and changed paths")
    for path in (report_path, changed_path):
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
    old, new = ContextDictionary.load(before), ContextDictionary.load(after)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    changed_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(dir=report_path.parent) as report_dir,
        tempfile.TemporaryDirectory(dir=changed_path.parent) as changed_dir,
    ):
        staged_report = Path(report_dir) / report_path.name
        staged_changed = Path(changed_dir) / changed_path.name
        with (
            output(staged_report, report=True) as write_report,
            output(staged_changed, report=False) as write_changed,
        ):
            for row in review(read_rows(source_path), old, new):
                write_report(row)
                if row["reprocess"]:
                    write_changed({"id": row["id"], "text": row["text"]})
        os.link(staged_report, report_path)
        try:
            os.link(staged_changed, changed_path)
        except OSError:
            report_path.unlink(missing_ok=True)
            raise


def correction(row: Row) -> tuple[str, str, ContextRule, ReadingOverride]:
    """Validate one human-approved correction and return its context rule."""

    if not isinstance(row, dict) or row.get("approved") is not True:
        raise ValueError("expected an explicitly approved correction")
    for field in ("id", "text", "surface", "pron", "reason"):
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError(f"expected a non-empty {field}")
    text, start, end = row["text"], row.get("start"), row.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("expected a non-empty character range in text")
    if text[start:end] != row["surface"]:
        raise ValueError("surface does not match text at the given offsets")
    left, right = row.get("left", ""), row.get("right", "")
    if not isinstance(left, str) or not isinstance(right, str):
        raise ValueError("left and right must be strings")
    accent = row.get("accent_type")
    if accent is not None and type(accent) is not int:
        raise ValueError("expected an integer or null accent_type")
    if not re.fullmatch("[ぁ-ゖー]+", row["pron"]):
        raise ValueError("expected a hiragana pronunciation")
    if accent is not None and not 0 <= accent <= len(split_moras(row["pron"])):
        raise ValueError("accent_type must be between zero and the mora count")
    if not (left or right):
        raise ValueError("specify left or right to avoid an unconditional rule")
    if not text[:start].endswith(left) or not text[end:].startswith(right):
        raise ValueError("context does not match the original text")
    rule = ContextRule(
        row["surface"],
        row["pron"],
        left,
        right,
        accent,
        priority=row.get("priority", 0),
        boundary=row.get("boundary", True),
    )
    return row["id"], text, rule, ReadingOverride(start, end, rule.pron, accent)


def build(
    base: ContextDictionary, history: Iterable[Row], source: Iterable[Row]
) -> ContextDictionary:
    """Build a dictionary only when all approved corrections remain effective."""

    rules = dict.fromkeys(base)
    expected: dict[str, tuple[str, set[ReadingOverride]]] = {}
    for number, entry in enumerate(history, 1):
        try:
            key, text, rule, override = correction(entry)
        except (TypeError, ValueError) as exc:
            bad_key: object = entry.get("id") if isinstance(entry, dict) else None
            raise ValueError(f"correction {number} (id {bad_key!r}): {exc}") from exc
        saved, spans = expected.setdefault(key, (text, set()))
        if saved != text:
            raise ValueError(f"inconsistent text for id {key!r}")
        spans.add(override)
        rules[rule] = None
    if not expected:
        raise ValueError("empty correction history")

    candidate = ContextDictionary(rules, normalize=base.normalize)
    seen: set[str] = set()
    for number, row in enumerate(source, 1):
        key, text = _valid_row(row, number, seen)
        if key in expected:
            expected_text, spans = expected.pop(key)
            if expected_text != text:
                raise ValueError(f"source text changed for id {key!r}")
            if not spans.issubset(candidate.find(text)):
                raise ValueError(f"conflicting or shadowed correction for id {key!r}")
    if expected:
        raise ValueError(f"missing source id {next(iter(expected))!r}")
    return candidate


def apply(
    source: str | Path,
    history: str | Path,
    before: str | Path,
    dest: str | Path,
) -> None:
    """Atomically publish a new context dictionary from approved history."""

    source_path, history_path, before_path, dest_path = map(Path, (source, history, before, dest))
    if not dest_path.name.endswith(".context.json"):
        raise ValueError("use a new .context.json destination")
    for path in (source_path, history_path):
        if path.suffix.lower() not in {".jsonl", ".parquet"}:
            raise ValueError(f"expected a .jsonl or .parquet path: {path}")
    candidate = build(
        ContextDictionary.load(before_path),
        read_rows(history_path, all_columns=True),
        read_rows(source_path),
    )
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_path.parent) as folder:
        staged = candidate.save(Path(folder) / dest_path.name)
        os.link(staged, dest_path)


# Keep the names used by the command-line examples available to callers that
# want the same operation without importing an example script.
run = review_file
apply_corrections = apply


def scan(
    rows: Iterable[Row],
    rules: ContextDictionary,
    analyzer: Analyzer,
    *,
    compare: Analyzer | None = None,
) -> Iterator[Row]:
    """Suggest spans for review. No confidence is inferred from disagreement."""
    seen: set[str] = set()
    for number, row in enumerate(rows, 1):
        key, text = _valid_row(row, number, seen)
        base = analyzer.analyze(text)
        other = compare.analyze(text) if compare else None
        proposals: dict[tuple[int, int], tuple[str, str | None]] = {}
        for match in rules.explain(text):
            suggested = match.override.pron if match.override else None
            if not suggested or suggested != span_pron(base, match.start, match.end):
                proposals[match.start, match.end] = (
                    "dictionary" if suggested else "conflict",
                    suggested,
                )
        for m in re.finditer("人気|市場|一日|目下|生物|上手|下手|今日|明日|大人|一人|日本橋", text):
            proposals.setdefault(m.span(), ("ambiguous", None))
        if other:
            # Compare complete runs ending at a shared token boundary.
            def boundaries(result: AnalysisResult) -> set[int]:
                return {
                    0,
                    len(result.text),
                    *(t.start for t in result.tokens),
                    *(t.end for t in result.tokens),
                }

            edges = boundaries(base) & boundaries(other)
            for start, end in pairwise(sorted(edges)):
                a = span_pron(base, start, end)
                b = span_pron(other, start, end)
                if a != b:
                    proposals.setdefault((start, end), ("models", b))
        for (start, end), (reason, pron) in sorted(proposals.items()):
            yield dict(
                id=key,
                text=text,
                surface=text[start:end],
                start=start,
                end=end,
                reason=reason,
                current=span_pron(base, start, end),
                other=span_pron(other, start, end) if other else None,
                pron=pron,
                approved=False,
            )
