"""Readings forced on spans of a text, and user dictionaries.

Built on the native constrained analysis (``mecari_engine_analyze_markup``, C ABI
v1 minor 3), which takes one line of Mecari's mcorpus markup. Upstream analyzes
only the annotated spans of such a line (unannotated text is kept as an
unanalyzed literal), so :meth:`Analyzer.analyze_with` first analyzes the text as
usual, then annotates *every* token: the overridden spans with the given
pronunciation, every other token with the pronunciation it already had. The
second, constrained analysis keeps all of them and predicts the accents again
in the new context.

The mcorpus parser turns the whitespace before an annotated span into a single
"preceding space" flag, so the markup carries each whitespace run between
tokens as one ASCII space. Normalization collapses whitespace runs the same way
(and strips it at both ends), so the analysis is unchanged; the offsets of the
result are then mapped back onto the original text.

Pure Python (no native calls here): the analyzer passes its own functions in.
"""

from __future__ import annotations

import csv
import itertools
import os
import re
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from os import PathLike
from pathlib import Path
from typing import Any

from .errors import AnalysisError
from .types import AnalysisResult, ReadingOverride, Token

__all__ = ["UserDictionary", "build_markup", "escape", "remap_compact"]

_MARKUP_SPECIAL = frozenset("{}()[]<>#\\")
# Characters that cannot appear in a pronunciation given by the user: markup
# syntax, accent marks, whitespace (it separates pron parts), and Mecari's
# special pronunciations.
_BAD_PRON = re.compile(r"[\s{}()\[\]<>#\\^!*∅]")
_EMPTY_PRON = "∅"
# str.isspace() characters that Mecari's normalization does not treat as
# whitespace (information separators); every other one becomes a space.
_NOT_SPACE = frozenset("\x1c\x1d\x1e\x1f")


def _is_space(c: str) -> bool:
    return c.isspace() and c not in _NOT_SPACE


def _has_content(s: str) -> bool:
    return any(not _is_space(c) for c in s)


def _leading_spaces(s: str) -> int:
    n = 0
    while n < len(s) and _is_space(s[n]):
        n += 1
    return n


_DICT_COLUMNS = (2, 3)
_DICT_FORMATS = frozenset(("tsv", "csv"))


def escape(text: str) -> str:
    """Escape the mcorpus special characters ``{}()[]<>#\\`` of plain text."""
    if not any(c in _MARKUP_SPECIAL for c in text):
        return text
    return "".join("\\" + c if c in _MARKUP_SPECIAL else c for c in text)


# --------------------------------------------------------------------------- overrides


def _as_override(item: Any) -> ReadingOverride:
    if isinstance(item, ReadingOverride):
        return item
    if isinstance(item, (tuple, list)) and len(item) in (3, 4):
        return ReadingOverride(*item)
    raise TypeError(
        "an override must be a ReadingOverride or a (start, end, pron[, accent_type]) tuple, "
        f"not {item!r}"
    )


def normalize_overrides(text: str, overrides: Iterable[Any]) -> list[ReadingOverride]:
    """Validate ``overrides`` against ``text``; trim whitespace at the span ends; sort.

    Raises :class:`ValueError` / :class:`TypeError` for invalid or overlapping spans.
    """
    out: list[ReadingOverride] = []
    for item in overrides:
        o = _as_override(item)
        for name in ("start", "end"):
            v = getattr(o, name)
            if not isinstance(v, int) or isinstance(v, bool):
                raise TypeError(f"override {name} must be int, not {type(v).__name__}")
        if not 0 <= o.start < o.end <= len(text):
            raise ValueError(
                f"override span [{o.start}, {o.end}) is empty or outside the text "
                f"(length {len(text)})"
            )
        if not isinstance(o.pron, str) or not o.pron or _BAD_PRON.search(o.pron):
            raise ValueError(
                f"invalid override pron {o.pron!r}: a non-empty string without whitespace, "
                "markup characters {}()[]<>#\\, accent marks ^! or special prons * ∅"
            )
        if o.accent_type is not None and (
            not isinstance(o.accent_type, int)
            or isinstance(o.accent_type, bool)
            or o.accent_type < 0
        ):
            raise ValueError(f"accent_type must be None or an int >= 0, not {o.accent_type!r}")
        s, e = o.start, o.end
        while s < e and _is_space(text[s]):
            s += 1
        while e > s and _is_space(text[e - 1]):
            e -= 1
        if s == e:
            raise ValueError(f"override span [{o.start}, {o.end}) contains only whitespace")
        if "\n" in text[s:e] or "\r" in text[s:e]:
            raise ValueError(f"override span [{o.start}, {o.end}) contains a line break")
        out.append(replace(o, start=s, end=e))
    out.sort(key=lambda o: (o.start, o.end))
    for prev, cur in itertools.pairwise(out):
        if cur.start < prev.end:
            raise ValueError(
                f"override spans overlap: [{prev.start}, {prev.end}) and [{cur.start}, {cur.end})"
            )
    return out


def _override_annotation(
    o: ReadingOverride, pitch: bool, split_moras: Callable[[str], Sequence[str]]
) -> str:
    if o.accent_type is None or not pitch:
        return "{" + o.pron + "}"
    moras = list(split_moras(o.pron))
    k = o.accent_type
    if k > len(moras):
        raise ValueError(
            f"accent_type {k} is larger than the number of moras of {o.pron!r} ({len(moras)})"
        )
    body = "".join(moras[:k]) + "!" + "".join(moras[k:]) if k else "".join(moras)
    return "(^" + body + ")"


def _token_annotation(token: Token) -> str:
    prons = [escape(p.pron) for p in token.pron_parts if p.pron]
    return "{" + " ".join(prons) + "}"


# --------------------------------------------------------------------------- markup


@dataclass(frozen=True, slots=True)
class _Unit:
    start: int
    end: int
    annotation: str
    #: An override with accent marks ``(^...)``: cannot be merged with neighbours.
    fixed: bool = False
    #: Given by the caller (not a token of the ordinary analysis).
    override: bool = False


def _subtract(start: int, end: int, spans: Sequence[ReadingOverride]) -> list[tuple[int, int]]:
    pieces = []
    pos = start
    for o in spans:
        if o.end <= pos or o.start >= end:
            continue
        if o.start > pos:
            pieces.append((pos, o.start))
        pos = max(pos, o.end)
    if pos < end:
        pieces.append((pos, end))
    return pieces


def build_units(  # noqa: PLR0913
    text: str,
    tokens: Sequence[Token],
    overrides: Sequence[ReadingOverride],
    analyze_piece: Callable[[str], AnalysisResult],
    *,
    pitch: bool,
    split_moras: Callable[[str], Sequence[str]],
) -> list[_Unit]:
    """Annotated spans covering every token: the overrides, and the other tokens
    (or the parts of tokens outside every override, analyzed on their own)."""
    units = []
    for o in overrides:
        ann = _override_annotation(o, pitch, split_moras)
        units.append(_Unit(o.start, o.end, ann, fixed=ann.startswith("("), override=True))
    for tok in tokens:
        if tok.start == tok.end:
            continue
        pieces = _subtract(tok.start, tok.end, overrides)
        if pieces == [(tok.start, tok.end)]:
            units.append(_Unit(tok.start, tok.end, _token_annotation(tok)))
            continue
        for s, e in pieces:
            sub = analyze_piece(text[s:e])
            units.extend(
                _Unit(s + st.start, s + st.end, _token_annotation(st))
                for st in sub.tokens
                if st.start != st.end
            )
    units.sort(key=lambda u: (u.start, u.end))
    return units


def _segments(text: str, units: Sequence[_Unit]) -> list[tuple[bool, int, _Unit]]:
    """For each unit: (preceded by a space flag, start of its segment in ``text``, unit).

    A whitespace-only gap between units becomes the parser's "preceding space"
    flag (one ASCII space in the analyzed text). Leading whitespace of the text is
    dropped (normalization strips it). Other gaps (e.g. characters that
    normalization deletes) are kept in front of the next span.
    """
    out: list[tuple[bool, int, _Unit]] = []
    cursor = 0
    for u in units:
        if u.start < cursor:
            raise AnalysisError(f"internal error: overlapping spans at {u.start}")
        gap = text[cursor : u.start]
        space, seg_start = False, u.start
        if gap and (out or _leading_spaces(gap) < len(gap)):
            ws = _leading_spaces(gap)
            space = ws > 0 and bool(out)
            seg_start = cursor + ws
        out.append((space, seg_start, u))
        cursor = u.end
    return out


def build_markup(
    text: str, units: Sequence[_Unit], normalize: Callable[[str], str] | None = None
) -> tuple[str, list[int]]:
    """The mcorpus line for ``units`` and, for each code point of the markup's text
    (what the library analyzes), its index in ``text``."""
    out: list[str] = []
    index: list[int] = []
    for space, seg_start, u in _segments(text, units):
        if space:
            out.append(" ")
            index.append(seg_start - 1)
        out.append(escape(text[seg_start : u.end]) + u.annotation)
        index.extend(range(seg_start, u.end))
    # Text after the last unit that normalization keeps (e.g. U+001D): left
    # unannotated, mecari_engine_analyze_markup analyzes it as usual. Dropped
    # when ``normalize`` deletes all of it.
    cursor = units[-1].end if units else 0
    tail = text[cursor:]
    end = len(tail)
    while end and _is_space(tail[end - 1]):
        end -= 1
    if end and (normalize is None or _has_content(normalize(tail[:end]))):
        out.append(escape(tail[:end]))
        index.extend(range(cursor, cursor + end))
    return "".join(out), index


def _merge(a: _Unit, b: _Unit) -> _Unit:
    parts = " ".join(x for x in (a.annotation[1:-1], b.annotation[1:-1]) if x)
    return _Unit(a.start, b.end, "{" + parts + "}", override=a.override or b.override)


def make_consistent(text: str, units: list[_Unit], normalize: Callable[[str], str]) -> list[_Unit]:
    """Merge neighbouring units until normalizing span by span (what the library
    does with the markup) gives the normalization of the whole text.

    Normalization is context dependent (e.g. ``ー`` between digits), so a token
    boundary can split a sequence it rewrites. Merged units carry the
    pronunciations of both as parts. Raises :class:`ValueError` when an
    override with accent marks would have to be merged, or when an override
    covers only characters that normalization deletes (e.g. U+00AD); other
    such units are dropped (their characters stay in the markup's text).
    """
    kept = []
    for u in units:
        if _has_content(normalize(text[u.start : u.end])):
            kept.append(u)
        elif u.override:
            raise ValueError(
                f"the override at [{u.start}, {u.end}) covers only characters that "
                "normalization deletes or turns into whitespace"
            )
    units = kept
    for _ in range(len(units)):
        segs = _segments(text, units)
        pieces = []
        starts = []
        pos = 0
        for space, seg_start, u in segs:
            piece = (" " if space else "") + normalize(text[seg_start : u.end])
            starts.append(pos)
            pieces.append(piece)
            pos += len(piece)
        joined = "".join(pieces)
        whole = normalize(
            "".join(
                (" " if space else "") + text[seg_start : u.end] for space, seg_start, u in segs
            )
        )
        if joined == whole:
            return units
        k = next(
            (i for i, (x, y) in enumerate(zip(joined, whole, strict=False)) if x != y),
            min(len(joined), len(whole)),
        )
        j = max(i for i, st in enumerate(starts) if st <= k) if starts else 0
        if j > 0 and starts[j] == k:
            j -= 1  # the difference starts at a boundary: merge with the previous unit
        if j + 1 >= len(units):
            j -= 1
        if j < 0:
            break
        a, b = units[j], units[j + 1]
        if a.fixed or b.fixed:
            raise ValueError(
                f"the override at [{(a if a.fixed else b).start}, {(a if a.fixed else b).end}) "
                "splits a character sequence that normalization rewrites as a whole; "
                "use a larger span or give no accent_type"
            )
        units[j : j + 2] = [_merge(a, b)]
    raise AnalysisError("internal error: could not make the markup consistent with normalization")


def _byte_offsets(text: str) -> list[int]:
    offsets = [0] * (len(text) + 1)
    total = 0
    for i, c in enumerate(text):
        total += len(c.encode("utf-8", "surrogatepass"))
        offsets[i + 1] = total
    return offsets


def remap_compact(raw: Sequence[Any], text: str, index: Sequence[int]) -> list[Any]:
    """Compact JSON of the markup's text rewritten onto ``text``.

    Offsets, surfaces and whitespace of every token refer to ``text`` afterwards;
    normalized offsets are unchanged (both texts normalize to the same string).
    """
    try:
        normalized_text, flags, _trailing, raw_tokens = raw
        byte = _byte_offsets(text)
        n = len(index)
        tokens = []
        prev_end = 0
        for t in raw_tokens:
            b, e = int(t[7]), int(t[8])
            if not 0 <= b <= e <= n:
                raise AnalysisError("token offsets outside of the markup text")
            start = index[b] if b < n else len(text)
            end = index[e - 1] + 1 if e > b else start
            start = max(start, prev_end)
            end = max(end, start)
            new = list(t)
            new[0] = text[start:end]
            new[2] = text[prev_end:start]
            new[3], new[4] = byte[start], byte[end]
            new[7], new[8] = start, end
            tokens.append(new)
            prev_end = end
    except (IndexError, TypeError, ValueError) as exc:
        raise AnalysisError(f"malformed compact analysis result: {exc}") from exc
    return [normalized_text, flags, text[prev_end:], tokens]


def text_of_compact(raw: Sequence[Any]) -> str:
    """The analyzed text of a compact result: every token's whitespace and surface."""
    _normalized, _flags, trailing, raw_tokens = raw
    return "".join(str(t[2]) + str(t[0]) for t in raw_tokens) + str(trailing)


# --------------------------------------------------------------------------- user dictionary


class UserDictionary:
    """Pronunciations of words, applied with :meth:`Analyzer.analyze_with`.

    Entries map a surface string (as written in the text) to a hiragana
    pronunciation (a reading for ``readings*`` models) and, optionally, an accent
    type (``0`` = heiban, ``n`` = the nucleus is mora ``n``; used by ``*_pitch``
    models only). :meth:`find` matches surfaces as plain substrings, leftmost
    first and longest first, without overlaps; it does not look at word
    boundaries, so ``京都`` also matches inside ``東京都``.
    """

    # _lengths: first character -> the distinct lengths of the surfaces starting
    # with it, longest first. find() tries one dict lookup per length instead of
    # comparing every surface with that first character (100k-entry dictionaries).
    __slots__ = ("_entries", "_lengths")

    def __init__(
        self,
        entries: Mapping[str, str | tuple[str, int | None]]
        | Iterable[tuple[str, str] | tuple[str, str, int | None]] = (),
    ) -> None:
        self._entries: dict[str, tuple[str, int | None]] = {}
        self._lengths: dict[str, list[int]] = {}
        items: Iterable[Any] = entries.items() if isinstance(entries, Mapping) else entries
        for item in items:
            surface, value = item[0], item[1:]
            if len(value) == 1 and isinstance(value[0], tuple):
                value = value[0]
            self.add(surface, *value)

    def add(self, surface: str, pron: str, accent_type: int | None = None) -> None:
        """Add (or replace) one entry."""
        if not isinstance(surface, str) or not surface or surface != surface.strip():
            raise ValueError(
                f"invalid surface {surface!r}: a non-empty string without whitespace at either end"
            )
        if "\n" in surface or "\r" in surface:
            raise ValueError(f"invalid surface {surface!r}: contains a line break")
        # Validate pron / accent_type the same way as an override.
        normalize_overrides(surface, [ReadingOverride(0, len(surface), pron, accent_type)])
        if surface not in self._entries:
            lengths = self._lengths.setdefault(surface[0], [])
            if len(surface) not in lengths:
                lengths.append(len(surface))
                lengths.sort(reverse=True)
        self._entries[surface] = (pron, accent_type)

    @classmethod
    def load(
        cls,
        path: str | PathLike[str],
        *,
        format: str = "auto",
        duplicate: str = "replace",
    ) -> UserDictionary:
        """Read a UTF-8 TSV or CSV dictionary.

        The file contains ``surface``, ``pron`` and an optional
        ``accent_type`` column.  ``format="auto"`` selects CSV for a
        ``.csv`` suffix and TSV for every other suffix, preserving the
        original ``UserDictionary.load(path)`` behaviour.  UTF-8 BOMs,
        quoted CSV/TSV fields and quoted newlines are accepted.  Empty lines
        and lines whose first field starts with ``#`` are skipped.  An empty
        ``accent_type`` column means ``None`` (predict).

        Duplicate surfaces replace the earlier entry by default, matching
        :meth:`add`.  Pass ``duplicate="error"`` when loading an input that
        must contain each surface only once.
        """
        fmt = cls._dictionary_format(path, format)
        if duplicate not in {"replace", "error"}:
            raise ValueError("duplicate must be 'replace' or 'error'")
        d = cls()
        delimiter = "," if fmt == "csv" else "\t"
        source = Path(path)
        try:
            with source.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, delimiter=delimiter, strict=True)
                try:
                    for cols in reader:
                        lineno = reader.line_num
                        if not cols or not any(col.strip() for col in cols):
                            continue
                        if cols[0].lstrip().startswith("#"):
                            continue
                        if len(cols) not in _DICT_COLUMNS:
                            raise ValueError(f"{source}:{lineno}: expected 2 or 3 {fmt} columns")
                        accent: int | None = None
                        if len(cols) == _DICT_COLUMNS[1] and cols[2].strip():
                            try:
                                accent = int(cols[2].strip())
                            except ValueError:
                                raise ValueError(
                                    f"{source}:{lineno}: accent_type must be an integer"
                                ) from None
                        if duplicate == "error" and cols[0] in d:
                            raise ValueError(f"{source}:{lineno}: duplicate surface {cols[0]!r}")
                        try:
                            d.add(cols[0], cols[1].strip(), accent)
                        except ValueError as exc:
                            raise ValueError(f"{source}:{lineno}: {exc}") from None
                except csv.Error as exc:
                    raise ValueError(
                        f"{source}:{reader.line_num}: malformed {fmt}: {exc}"
                    ) from None
        except UnicodeDecodeError as exc:
            raise ValueError(f"{source}: invalid UTF-8: {exc}") from None
        return d

    @staticmethod
    def _dictionary_format(path: str | PathLike[str], format: str) -> str:
        if format == "auto":
            format = "csv" if Path(path).suffix.lower() == ".csv" else "tsv"
        if format not in _DICT_FORMATS:
            raise ValueError("format must be 'auto', 'tsv' or 'csv'")
        return format

    def save(self, path: str | PathLike[str], *, format: str = "auto") -> Path:
        """Atomically write this dictionary as UTF-8 TSV or CSV and return its path.

        ``format="auto"`` uses CSV for a ``.csv`` suffix and TSV otherwise.
        The output has no header, uses a deterministic LF line ending, and
        writes an empty accent column for entries whose accent should be
        predicted.
        """
        fmt = self._dictionary_format(path, format)
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        delimiter = "," if fmt == "csv" else "\t"
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
                for surface, pron, accent in self:
                    writer.writerow((surface, pron, "" if accent is None else accent))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return destination

    def copy(self) -> UserDictionary:
        """Return an independent mutable copy of this dictionary."""
        return type(self)(self)

    def snapshot(self) -> UserDictionary:
        """Return a copy suitable for an immutable configuration snapshot.

        The returned object can still be modified by its owner with
        :meth:`add`; modifying it never changes this dictionary.
        """
        return self.copy()

    def with_entry(self, surface: str, pron: str, accent_type: int | None = None) -> UserDictionary:
        """Return a copy with one entry added or replaced."""
        result = self.copy()
        result.add(surface, pron, accent_type)
        return result

    def updated(
        self,
        entries: Mapping[str, str | tuple[str, int | None]]
        | Iterable[tuple[str, str] | tuple[str, str, int | None]],
    ) -> UserDictionary:
        """Return a copy with all ``entries`` added in input order."""
        result = self.copy()
        incoming: Iterable[Any] = entries.items() if isinstance(entries, Mapping) else entries
        for item in incoming:
            surface, value = item[0], item[1:]
            if len(value) == 1 and isinstance(value[0], tuple):
                value = value[0]
            result.add(surface, *value)
        return result

    def without(self, surface: str) -> UserDictionary:
        """Return a copy without ``surface``; missing surfaces are ignored."""
        if not isinstance(surface, str):
            raise TypeError(f"surface must be str, not {type(surface).__name__}")
        result = self.copy()
        if surface in result._entries:
            del result._entries[surface]
            result._lengths = {}
            for entry in result._entries:
                result._lengths.setdefault(entry[0], []).append(len(entry))
            for lengths in result._lengths.values():
                lengths.sort(reverse=True)
        return result

    def remove(self, surface: str) -> UserDictionary:
        """Alias for :meth:`without`, returning a new dictionary."""
        return self.without(surface)

    def find(self, text: str) -> list[ReadingOverride]:
        """Overrides for every match in ``text`` (leftmost, then longest, no overlaps)."""
        found: list[ReadingOverride] = []
        i, n = 0, len(text)
        lengths, entries = self._lengths, self._entries
        while i < n:
            for length in lengths.get(text[i], ()):
                if i + length > n:
                    continue
                entry = entries.get(text[i : i + length])
                if entry is not None:
                    found.append(ReadingOverride(i, i + length, entry[0], entry[1]))
                    i += length
                    break
            else:
                i += 1
        return found

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, surface: object) -> bool:
        return surface in self._entries

    def __iter__(self) -> Iterator[tuple[str, str, int | None]]:
        for surface, (pron, accent) in self._entries.items():
            yield surface, pron, accent

    def __repr__(self) -> str:
        return f"UserDictionary({len(self)} entries)"
