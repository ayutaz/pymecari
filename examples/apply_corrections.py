"""Import explicitly approved corrections into a new context dictionary.

See docs/DATASET_PREPROCESSING.md. Run review_readings.py on the result
before reprocessing a corpus. Neither example needs a model.
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path

from review_readings import Row, read_rows

from pymecari import ContextDictionary, ContextRule, ReadingOverride
from pymecari.phonemes import split_moras


def correction(row: Row) -> tuple[str, str, ContextRule, ReadingOverride]:
    """Validate one reviewed span against its original, unnormalized text."""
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
    accent = row.get("accent_type")
    if accent is not None and type(accent) is not int:
        raise ValueError("expected an integer or null accent_type")
    if not re.fullmatch("[ぁ-ゖー]+", row["pron"]):
        raise ValueError("expected a hiragana pronunciation")
    if accent is not None and not 0 <= accent <= len(split_moras(row["pron"])):
        raise ValueError("accent_type must be between zero and the mora count")
    rule = ContextRule(row["surface"], row["pron"], left, right, accent)
    if not (left or right):
        raise ValueError("specify left or right to avoid an unconditional rule")
    if not text[:start].endswith(left) or not text[end:].startswith(right):
        raise ValueError("context does not match the original text")
    return row["id"], text, rule, ReadingOverride(start, end, rule.pron, accent)


def build(
    base: ContextDictionary, history: Iterable[Row], source: Iterable[Row]
) -> ContextDictionary:
    """Reject stale rows and verify that all approved overrides actually win."""
    rules = dict.fromkeys(base)
    expected: dict[str, tuple[str, set[ReadingOverride]]] = {}
    for number, entry in enumerate(history, 1):
        try:
            key, text, rule, override = correction(entry)
        except (TypeError, ValueError) as exc:
            key = entry.get("id") if isinstance(entry, dict) else None
            raise ValueError(f"correction {number} (id {key!r}): {exc}") from exc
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
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise ValueError(f"source row {number}: expected string text")
        key = row.get("id")
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError(f"source row {number}: expected a unique string id")
        seen.add(key)
        if key in expected:
            text, spans = expected.pop(key)
            if text != row["text"]:
                raise ValueError(f"source text changed for id {key!r}")
            if not spans.issubset(candidate.find(text)):
                raise ValueError(f"conflicting or shadowed correction for id {key!r}")
    if expected:
        raise ValueError(f"missing source id {next(iter(expected))!r}")
    return candidate


def run(source: Path, history: Path, before: Path, dest: Path) -> None:
    if not dest.name.endswith(".context.json"):
        raise ValueError("use a new .context.json destination")
    for path in (source, history):
        if path.suffix.lower() not in {".jsonl", ".parquet"}:
            raise ValueError(f"expected a .jsonl or .parquet path: {path}")
    candidate = build(
        ContextDictionary.load(before), read_rows(history, all_columns=True), read_rows(source)
    )
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        staged = candidate.save(Path(folder) / dest.name)
        os.link(staged, dest)  # Publish only a complete file, never replace an existing one.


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
