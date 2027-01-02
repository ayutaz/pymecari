"""Literal, context-dependent pronunciation rules on original text offsets."""

from __future__ import annotations

import json
import os
import tempfile
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from os import PathLike
from pathlib import Path
from typing import Any

from ._markup import UserDictionary
from .types import ReadingOverride

_FORMAT = "pymecari-context-v1"
_PROFILE = "pymecari-context-v2"


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _is_variation_selector(char: str) -> bool:
    # Unicode variation selectors: BMP and supplementary-plane ranges.
    # These are deliberately kept local to offset normalization rather than
    # treated as general combining marks.
    _BMP_START, _BMP_END = 0xFE00, 0xFE0F
    _SUPPLEMENTARY_START, _SUPPLEMENTARY_END = 0xE0100, 0xE01EF
    codepoint = ord(char)
    return (
        _BMP_START <= codepoint <= _BMP_END
        or _SUPPLEMENTARY_START <= codepoint <= _SUPPLEMENTARY_END
    )


def _fold_offsets(text: str) -> tuple[str, dict[int, int]]:
    # Only allow complete original units. A ligature cannot be partially replaced.
    pieces = []
    offsets = {0: 0}
    start = size = 0
    for i in range(1, len(text) + 1):
        # Variation selectors are category Mn but have combining() == 0 on
        # CPython. Keep them with their base character so a normalized rule
        # cannot override only the base of an IVS sequence and leave the
        # selector uncovered.
        variation_selector = i < len(text) and _is_variation_selector(text[i])
        if i < len(text) and (
            unicodedata.combining(text[i]) or text[i] in "ﾞﾟ" or variation_selector
        ):
            continue
        part = _fold(text[start:i])
        # IVS is metadata on the preceding ideograph, not a separate
        # character that a reading rule can cover. Keep it in the original
        # offset span while omitting it from the normalized matching text.
        part = "".join(char for char in part if not _is_variation_selector(char))
        pieces.append(part)
        size += len(part)
        offsets[size] = i
        start = i
    normalized = "".join(pieces)
    folded = _fold(text)
    folded_without_variation_selectors = "".join(
        char for char in folded if not _is_variation_selector(char)
    )
    if normalized != folded_without_variation_selectors:
        # Cross-unit composition (e.g. Hangul Jamo). Never guess an internal offset.
        return folded, {0: 0, len(folded): len(text)}
    return normalized, offsets


def _identifier(c: str) -> bool:
    return c.isdecimal() or (c.isascii() and c.isalpha()) or c == "_"


def _joined(inner: str, outer: str, beyond: str) -> bool:
    inner, outer, beyond = _fold(inner), _fold(outer), _fold(beyond)
    if not outer or not _identifier(inner):
        return False
    if _identifier(outer):
        return True
    if outer in {"@", "/"} or (outer in {"-", "."} and _identifier(beyond)):
        return True
    return inner.isdecimal() and outer in {",", ":", "~", "〜"} and beyond.isdecimal()


def _bounded(text: str, start: int, end: int) -> bool:
    if start and text[start].isdecimal():
        if text.endswith(("昭和", "平成", "令和"), 0, start) and "年" in text[start:end]:
            return False
        prev = text[start - 1]
        if prev in "+-−〜~" or (
            prev in "年月時"
            and start > 1
            and (text[start - 2].isdecimal() or text[start - 2] == "元")
            and text[end - 1] in "月日分"
        ):
            return False
    if (
        end < len(text)
        and text[end].isdecimal()
        and (text[start].isdecimal() or text.startswith(("令和", "昭和", "平成"), start))
        and text[end - 1] in "年月時"
    ):
        return False
    return not (
        (start and _joined(text[start], text[start - 1], text[start - 2] if start > 1 else ""))
        or (end < len(text) and _joined(text[end - 1], text[end], text[end + 1 : end + 2]))
    )


@dataclass(frozen=True, slots=True)
class ContextRule:
    """A surface with optional literal text immediately before and after it."""

    surface: str
    pron: str
    left: str = ""
    right: str = ""
    accent_type: int | None = None
    priority: int = 0
    boundary: bool = True

    def __post_init__(self) -> None:
        if type(self.priority) is not int or type(self.boundary) is not bool:
            raise ValueError("priority must be an integer and boundary must be boolean")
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


def _decision(start: int, end: int, winners: list[ContextRule]) -> ContextMatch:
    values = {(r.pron, r.accent_type) for r in winners}
    override = None
    if len(values) == 1:
        pron, accent = values.pop()
        override = ReadingOverride(start, end, pron, accent)
    return ContextMatch(start, end, tuple(winners), override)


class ContextDictionary:
    """A snapshot of context rules for Analyzer.analyze_with and Analyzer.to_markup.

    Prefer the leftmost eligible surface, then the longest, then the highest
    priority, then the most context characters. Ties with distinct readings or accents
    leave the span unforced. Inspect those decisions with explain().
    """

    __slots__ = ("_index", "_normalize", "_rules")

    def __init__(self, rules: Iterable[ContextRule], *, normalize: bool = False) -> None:
        if type(normalize) is not bool:
            raise ValueError("normalize must be boolean")
        self._normalize = normalize
        self._rules = tuple(rules)
        # Group by first character and length. Thousands of product codes
        # sharing a prefix then cost one lookup per distinct length.
        self._index: dict[str, dict[int, dict[str, list[tuple[ContextRule, ContextRule]]]]] = {}
        seen: set[ContextRule] = set()
        for rule in self._rules:
            if not isinstance(rule, ContextRule):
                raise TypeError("expected a ContextRule")
            if rule in seen:
                raise ValueError(f"duplicate context rule for {rule.surface!r}")
            seen.add(rule)
            key = (
                replace(
                    rule,
                    surface=_fold(rule.surface),
                    left=_fold(rule.left),
                    right=_fold(rule.right),
                )
                if normalize
                else rule
            )
            lengths = self._index.setdefault(key.surface[0], {})
            group = lengths.setdefault(len(key.surface), {})
            group.setdefault(key.surface, []).append((key, rule))
        for char, table in self._index.items():
            self._index[char] = dict(sorted(table.items(), reverse=True))

    @property
    def normalize(self) -> bool:
        """Whether matching uses NFKC while reporting original string positions."""
        return self._normalize

    def __iter__(self) -> Iterator[ContextRule]:
        return iter(self._rules)

    def _match(self, text: str, start: int, offsets: dict[int, int] | None) -> ContextMatch | None:
        lengths = self._index.get(text[start])
        if not lengths:
            return None
        for length, group in lengths.items():
            end = start + length
            if end > len(text) or (offsets is not None and end not in offsets):
                continue
            winners: list[ContextRule] = []
            best = None
            for key, rule in group.get(text[start:end], []):
                if key.boundary and not _bounded(text, start, end):
                    continue
                if not (text.endswith(key.left, 0, start) and text.startswith(key.right, end)):
                    continue
                if offsets is not None and (
                    start - len(key.left) not in offsets or end + len(key.right) not in offsets
                ):
                    continue
                rank = (key.priority, len(key.left) + len(key.right))
                if best is None or rank > best:
                    best = rank
                    winners.clear()
                if rank == best:
                    winners.append(rule)
            if winners:
                lo, hi = (start, end) if offsets is None else (offsets[start], offsets[end])
                return _decision(lo, hi, winners)
        return None

    def explain(self, text: str) -> list[ContextMatch]:
        """Return the matching rules and conflicts before explicit overrides."""
        if not isinstance(text, str):
            raise TypeError("text must be str")
        offsets = None
        has_variation_selector = any(_is_variation_selector(char) for char in text)
        if self._normalize and (
            has_variation_selector or not unicodedata.is_normalized("NFKC", text)
        ):
            text, offsets = _fold_offsets(text)
        decisions = []
        until = 0
        for start in range(len(text)):
            if offsets is not None and start not in offsets:
                continue
            if (start if offsets is None else offsets[start]) < until:
                continue
            match = self._match(text, start, offsets)
            if match is not None:
                decisions.append(match)
                until = match.end
        return decisions

    def find(self, text: str) -> list[ReadingOverride]:
        """Return only resolved, non-overlapping overrides."""
        return [m.override for m in self.explain(text) if m.override is not None]

    @classmethod
    def _from_bytes(cls, data: bytes) -> ContextDictionary:
        rules, normalize = cls._parse(data)
        return cls(rules, normalize=normalize)

    @staticmethod
    def _parse(data: bytes) -> tuple[list[ContextRule], bool]:
        obj = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_object)
        if (
            isinstance(obj, dict)
            and obj.get("format") == _PROFILE
            and set(obj) == {"format", "normalize", "rules"}
        ):
            normalize = obj["normalize"]
        elif (
            isinstance(obj, dict)
            and obj.get("format") == _FORMAT
            and set(obj) == {"format", "rules"}
        ):
            normalize = False
        else:
            raise ValueError(f"expected a {_FORMAT} object with format and rules")
        if not isinstance(obj["rules"], list):
            raise ValueError("rules must be an array")
        rules = []
        for index, entry in enumerate(obj["rules"], 1):
            try:
                rules.append(ContextRule(**entry))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"rule {index}: {exc}") from exc
        return rules, normalize

    @classmethod
    def load(cls, path: str | PathLike[str]) -> ContextDictionary:
        """Read a UTF-8 JSON dictionary saved by save()."""
        return cls._from_bytes(Path(path).read_bytes())

    def save(self, path: str | PathLike[str]) -> Path:
        """Atomically write UTF-8 JSON. Use a .context.json suffix for the CLI."""
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "format": _PROFILE,
            "normalize": self.normalize,
            "rules": [asdict(rule) for rule in self],
        }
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
