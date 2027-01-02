"""Safe, offset-preserving ruby and small SSML adapters.

The adapters deliberately handle markup only. They do not infer audio timing,
and they do not interpret arbitrary HTML or SSML. Readings are converted to
the existing :class:`ReadingOverride` type so constrained analysis keeps one
validation path and one set of offset rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING, cast

from ._markup import normalize_overrides
from .types import AnalysisResult, ReadingOverride

if TYPE_CHECKING:
    from .analyzer import Analyzer

__all__ = [
    "MarkupOverrides",
    "analyze_ruby",
    "analyze_ssml",
    "parse_ruby",
    "parse_ssml",
    "to_reading_text",
    "to_ruby",
]


@dataclass(frozen=True, slots=True)
class MarkupOverrides:
    """Plain text and validated overrides extracted from one markup string."""

    text: str
    overrides: tuple[ReadingOverride, ...]


def _html_escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def to_reading_text(result: AnalysisResult) -> str:
    """Return the analyzed reading while preserving original token spacing."""

    pieces: list[str] = []
    cursor = 0
    for token in result.tokens:
        pieces.append(result.text[cursor : token.start])
        pieces.append(token.pron)
        cursor = token.end
    pieces.append(result.text[cursor:])
    return "".join(pieces)


def to_ruby(result: AnalysisResult, *, include_plain: bool = True) -> str:
    """Render an analysis as escaped HTML ruby markup.

    Token boundaries and whitespace come from ``result``. Tokens without a
    pronunciation, such as punctuation or pauses, remain plain text. This
    output has no timing information and must retain caller cue timestamps.
    """

    pieces: list[str] = []
    cursor = 0
    for token in result.tokens:
        pieces.append(_html_escape(result.text[cursor : token.start]))
        surface = result.text[token.start : token.end]
        pron = token.pron
        if pron:
            rb = f"<rb>{_html_escape(surface)}</rb>" if include_plain else _html_escape(surface)
            pieces.append(f"<ruby>{rb}<rt>{_html_escape(pron)}</rt></ruby>")
        else:
            pieces.append(_html_escape(surface))
        cursor = token.end
    pieces.append(_html_escape(result.text[cursor:]))
    return "".join(pieces)


class _RubyParser(HTMLParser):
    _allowed = frozenset({"ruby", "rb", "rt", "rp"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.output: list[str] = []
        self.frames: list[dict[str, object]] = []
        self.overrides: list[tuple[int, int, str]] = []

    def _current(self) -> dict[str, object] | None:
        return self.frames[-1] if self.frames else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag not in self._allowed:
            raise ValueError(f"unsupported ruby tag <{tag}>")
        attrs_map = dict(attrs)
        if tag == "ruby":
            if self.frames:
                raise ValueError("nested ruby elements are not supported")
            self.frames.append(
                {
                    "base": [],
                    "reading": [],
                    "mode": "base",
                    "attrs": attrs_map,
                    "saw_reading": False,
                }
            )
            return
        frame = self._current()
        if frame is None:
            raise ValueError(f"unexpected ruby tag <{tag}>")
        if tag == "rb":
            if frame["saw_reading"]:
                raise ValueError("ruby base text must precede <rt>")
            frame["mode"] = "base"
        elif tag == "rt":
            if frame["reading"]:
                raise ValueError("ruby contains more than one <rt>")
            frame["saw_reading"] = True
            frame["mode"] = "reading"
        else:
            frame["mode"] = "rp"

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "rp":
            raise ValueError(f"self-closing ruby tag <{tag}> is not supported")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "ruby":
            if not self.frames:
                raise ValueError("unexpected </ruby>")
            frame = self.frames.pop()
            base = "".join(frame["base"])  # type: ignore[arg-type]
            reading = "".join(frame["reading"])  # type: ignore[arg-type]
            if not base or not reading:
                raise ValueError("ruby requires non-empty base text and reading")
            start = len("".join(self.output))
            self.output.append(base)
            self.overrides.append((start, start + len(base), reading))
            return
        if tag not in {"rb", "rt", "rp"} or not self.frames:
            raise ValueError(f"unexpected ruby closing tag </{tag}>")
        self.frames[-1]["mode"] = "base"

    def handle_data(self, data: str) -> None:
        frame = self._current()
        if frame is None:
            self.output.append(data)
            return
        mode = frame["mode"]
        if mode == "base":
            if frame["saw_reading"] and data:
                raise ValueError("ruby base text must precede <rt>")
            cast(list[str], frame["base"]).append(data)
        elif mode == "reading":
            cast(list[str], frame["reading"]).append(data)

    def finish(self) -> MarkupOverrides:
        if self.frames:
            raise ValueError("unclosed ruby element")
        text = "".join(self.output)
        overrides = normalize_overrides(
            text, (ReadingOverride(s, e, p) for s, e, p in self.overrides)
        )
        return MarkupOverrides(text, tuple(overrides))


def parse_ruby(markup: str) -> MarkupOverrides:
    """Parse restricted HTML ruby into plain text and reading spans."""

    if not isinstance(markup, str):
        raise TypeError(f"markup must be str, not {type(markup).__name__}")
    parser = _RubyParser()
    try:
        parser.feed(markup)
        parser.close()
    except (ValueError, AssertionError) as exc:
        raise ValueError(str(exc)) from exc
    return parser.finish()


class _SsmlParser(HTMLParser):
    _allowed = frozenset({"speak", "sub", "phoneme"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.output: list[str] = []
        self.frames: list[tuple[str, int, str]] = []
        self.overrides: list[tuple[int, int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag not in self._allowed:
            raise ValueError(f"unsupported SSML tag <{tag}>")
        if any(kind == tag for kind, _, _ in self.frames):
            raise ValueError(f"nested SSML <{tag}> is not supported")
        values = dict(attrs)
        if tag == "speak":
            if self.frames:
                raise ValueError("<speak> must be the outermost SSML element")
            self.frames.append((tag, len("".join(self.output)), ""))
            return
        if tag == "sub":
            pron = values.get("alias")
        else:
            if values.get("alphabet", "x-mecari") != "x-mecari":
                raise ValueError("only SSML alphabet='x-mecari' is supported")
            pron = values.get("ph")
        if not pron:
            raise ValueError(f"SSML <{tag}> requires a pronunciation attribute")
        self.frames.append((tag, len("".join(self.output)), pron))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if not self.frames or self.frames[-1][0] != tag:
            raise ValueError(f"unexpected SSML closing tag </{tag}>")
        kind, start, pron = self.frames.pop()
        if kind == "speak":
            return
        end = len("".join(self.output))
        if end <= start:
            raise ValueError(f"SSML <{kind}> requires non-empty text")
        self.overrides.append((start, end, pron))

    def handle_data(self, data: str) -> None:
        self.output.append(data)

    def finish(self) -> MarkupOverrides:
        if self.frames:
            raise ValueError("unclosed SSML element")
        text = "".join(self.output)
        overrides = normalize_overrides(
            text, (ReadingOverride(s, e, p) for s, e, p in self.overrides)
        )
        return MarkupOverrides(text, tuple(overrides))


def parse_ssml(markup: str) -> MarkupOverrides:
    """Parse ``speak``, ``sub`` and ``phoneme alphabet='x-mecari'`` only."""

    if not isinstance(markup, str):
        raise TypeError(f"markup must be str, not {type(markup).__name__}")
    parser = _SsmlParser()
    try:
        parser.feed(markup)
        parser.close()
    except (ValueError, AssertionError) as exc:
        raise ValueError(str(exc)) from exc
    return parser.finish()


def analyze_ruby(analyzer: Analyzer, markup: str) -> AnalysisResult:
    """Parse ruby and analyze its plain text with the specified readings."""

    parsed = parse_ruby(markup)
    return analyzer.analyze_with(parsed.text, parsed.overrides)


def analyze_ssml(analyzer: Analyzer, markup: str) -> AnalysisResult:
    """Parse supported SSML and analyze its plain text with explicit readings."""

    parsed = parse_ssml(markup)
    return analyzer.analyze_with(parsed.text, parsed.overrides)
