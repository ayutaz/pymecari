"""Literal, context-dependent pronunciation rules on original text offsets."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from os import PathLike
from pathlib import Path
from typing import Any

from ._markup import UserDictionary
from .types import ReadingOverride

_FORMAT = "pymecari-context-v1"


@dataclass(frozen=True, slots=True)
class ContextRule:
    """A surface with optional literal text immediately before and after it."""

    surface: str
    pron: str
    left: str = ""
    right: str = ""
    accent_type: int | None = None

    def __post_init__(self) -> None:
        # Share all surface, pronunciation and accent checks with the flat dictionary.
        UserDictionary().add(self.surface, self.pron, self.accent_type)
        for side in (self.left, self.right):
            if not isinstance(side, str) or "\n" in side or "\r" in side:
                raise ValueError("left and right must be single-line strings")
        for value in (self.surface, self.pron, self.left, self.right):
            value.encode("utf-8")


@dataclass(frozen=True, slots=True)
class ContextMatch:
    """Highest-ranked rules for one span. A conflict has no override."""

    start: int
    end: int
    rules: tuple[ContextRule, ...]
    override: ReadingOverride | None


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate key in context dictionary")
    return obj


class ContextDictionary:
    """A snapshot of context rules for Analyzer.analyze_with and Analyzer.to_markup.

    Prefer the leftmost eligible surface, then the longest, then the most
    context characters. Equal scores with different pronunciations or accents
    leave the span unforced. Inspect those decisions with explain().
    """

    __slots__ = ("_index", "_rules")

    def __init__(self, rules: Iterable[ContextRule]) -> None:
        self._rules = tuple(rules)
        self._index: dict[str, list[ContextRule]] = {}
        seen: set[ContextRule] = set()
        for rule in self._rules:
            if not isinstance(rule, ContextRule):
                raise TypeError("expected a ContextRule")
            if rule in seen:
                raise ValueError(f"duplicate context rule for {rule.surface!r}")
            seen.add(rule)
            self._index.setdefault(rule.surface[0], []).append(rule)

    def __iter__(self) -> Iterator[ContextRule]:
        return iter(self._rules)

    def _match(self, text: str, start: int) -> ContextMatch | None:
        best = (0, 0)
        winners: list[ContextRule] = []
        for rule in self._index.get(text[start], []):
            end = start + len(rule.surface)
            if not (
                text.startswith(rule.surface, start)
                and text.endswith(rule.left, 0, start)
                and text.startswith(rule.right, end)
            ):
                continue
            rank = (len(rule.surface), len(rule.left) + len(rule.right))
            if rank > best:
                best = rank
                winners.clear()
            if rank == best:
                winners.append(rule)
        if not winners:
            return None
        end = start + best[0]
        values = {(r.pron, r.accent_type) for r in winners}
        override = None
        if len(values) == 1:
            pron, accent = values.pop()
            override = ReadingOverride(start, end, pron, accent)
        return ContextMatch(start, end, tuple(winners), override)

    def explain(self, text: str) -> list[ContextMatch]:
        """Return the matching rules and conflicts before explicit overrides."""
        if not isinstance(text, str):
            raise TypeError("text must be str")
        decisions = []
        start = 0
        while start < len(text):
            match = self._match(text, start)
            if match is None:
                start += 1
            else:
                decisions.append(match)
                start = match.end
        return decisions

    def find(self, text: str) -> list[ReadingOverride]:
        """Return only resolved, non-overlapping overrides."""
        return [m.override for m in self.explain(text) if m.override is not None]

    @classmethod
    def _from_bytes(cls, data: bytes) -> ContextDictionary:
        obj = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_object)
        if not isinstance(obj, dict) or set(obj) != {"format", "rules"} or obj["format"] != _FORMAT:
            raise ValueError(f"expected a {_FORMAT} object with format and rules")
        if not isinstance(obj["rules"], list):
            raise ValueError("rules must be an array")
        rules = []
        for index, entry in enumerate(obj["rules"], 1):
            try:
                rules.append(ContextRule(**entry))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"rule {index}: {exc}") from exc
        return cls(rules)

    @classmethod
    def load(cls, path: str | PathLike[str]) -> ContextDictionary:
        """Read a UTF-8 JSON dictionary saved by save()."""
        return cls._from_bytes(Path(path).read_bytes())

    def save(self, path: str | PathLike[str]) -> Path:
        """Atomically write UTF-8 JSON. Use a .context.json suffix for the CLI."""
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = {"format": _FORMAT, "rules": [asdict(rule) for rule in self]}
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=dest.parent, delete=False
            ) as stream:
                temp = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, dest)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return dest
