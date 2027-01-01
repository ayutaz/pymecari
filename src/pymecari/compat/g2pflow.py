"""Optional bridge to g2pflow 0.5.1's Japanese kana converter."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from ..phonemes import _to_katakana
from ..types import AnalysisResult


def convert_readings(result: AnalysisResult, converter: Any) -> list[Any]:
    """Use a configured JapaneseKanaConverter without a second reading engine.

    Only continuous spoken Japanese spans are supported. Split punctuation
    and other silent tokens outside this adapter. Pass a pronunciation model
    and a local g2pflow kana dictionary matching the destination voice.
    """
    if result.model.pron_type != "prons":
        raise ValueError("expected a pronunciation model")
    backend = import_module("g2pflow.converters.japanese")
    segments = []
    candidates = []
    cursor = 0
    for token in result.tokens:
        if (
            token.start != cursor
            or not token.pron
            or token.end <= cursor
            or token.surface != result.text[token.start : token.end]
        ):
            raise ValueError("split silent or unaligned spans before passing text to g2pflow")
        kana = _to_katakana(token.pron)
        segments.append(backend.KanaSegment(token.start, token.end, token.surface, kana, kana))
        candidates.append([backend.KanaReading(kana, pronunciation=kana)])
        cursor = token.end
    if cursor != len(result.text):
        raise ValueError("uncovered text after the last token")
    words = list(converter.convert_readings(segments, candidates, max_readings=1))
    if "".join(w.text for w in words) != result.text or any(not w.readings for w in words):
        raise ValueError("g2pflow did not cover all readings")
    return words


@dataclass(frozen=True)
class ReadingSpan:
    start: int
    end: int
    text: str
    words: tuple[Any, ...]


def convert_spans(result: AnalysisResult, converter: Any) -> list[ReadingSpan]:
    """Preserve punctuation, spaces and silent spans with an empty word sequence."""
    if result.model.pron_type != "prons":
        raise ValueError("expected a pronunciation model")
    backend = import_module("g2pflow.converters.japanese")
    spans = []
    cursor = 0
    for t in result.tokens:
        if (
            not cursor <= t.start < t.end <= len(result.text)
            or t.surface != result.text[t.start : t.end]
        ):
            raise ValueError("unaligned token")
        if t.start > cursor:
            spans.append(ReadingSpan(cursor, t.start, result.text[cursor : t.start], ()))
        words: tuple[Any, ...] = ()
        if t.pron:
            kana = _to_katakana(t.pron)
            segment = backend.KanaSegment(t.start, t.end, t.surface, kana, kana)
            reading = backend.KanaReading(kana, pronunciation=kana)
            words = tuple(converter.convert_readings([segment], [[reading]], max_readings=1))
            if "".join(w.text for w in words) != t.surface or any(not w.readings for w in words):
                raise ValueError("g2pflow did not cover the token")
        spans.append(ReadingSpan(t.start, t.end, t.surface, words))
        cursor = t.end
    if cursor < len(result.text):
        spans.append(ReadingSpan(cursor, len(result.text), result.text[cursor:], ()))
    return spans


def iter_spans(results: Iterable[AnalysisResult], converter: Any) -> Iterator[list[ReadingSpan]]:
    for result in results:
        yield convert_spans(result, converter)
