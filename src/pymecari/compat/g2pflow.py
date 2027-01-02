"""Optional bridge to g2pflow 0.5.1's Japanese kana converter."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from ..candidates import AnalysisCandidate
from ..phonemes import _to_katakana
from ..types import AnalysisResult


def _candidate_pronunciation(value: object) -> str:
    """Extract one explicit kana pronunciation from an N-best value.

    The native N-best API intentionally has no dependency on g2pflow types.
    Accepting the small set of attribute names used by its candidate objects
    keeps this bridge usable with both strings and those API objects without
    guessing a reading from arbitrary objects.
    """
    if isinstance(value, str):
        return value
    for name in ("pronunciation", "pron", "kana"):
        candidate = getattr(value, name, None)
        if isinstance(candidate, str):
            return candidate
    raise TypeError("g2pflow candidates must be strings or objects with a kana pronunciation")


def _prepare_readings(
    result: AnalysisResult,
    candidate_readings: Sequence[Sequence[object]] | None,
) -> tuple[Any, list[Any], list[list[Any]]]:
    """Build g2pflow segments and ordered candidate lists for spoken tokens."""
    if result.model.pron_type != "prons":
        raise ValueError("expected a pronunciation model")
    backend = import_module("g2pflow.converters.japanese")
    if candidate_readings is not None and len(candidate_readings) != len(result.tokens):
        raise ValueError("candidate_readings must contain one list for every token")
    segments = []
    candidates = []
    cursor = 0
    for index, token in enumerate(result.tokens):
        if (
            token.start != cursor
            or not token.pron
            or token.end <= cursor
            or token.surface != result.text[token.start : token.end]
        ):
            raise ValueError("split silent or unaligned spans before passing text to g2pflow")
        kana = _to_katakana(token.pron)
        segments.append(backend.KanaSegment(token.start, token.end, token.surface, kana, kana))
        values = [kana] if candidate_readings is None else list(candidate_readings[index])
        if not values:
            raise ValueError(f"candidate_readings[{index}] is empty")
        rows = []
        for value in values:
            pronunciation = _to_katakana(_candidate_pronunciation(value))
            if not pronunciation:
                raise ValueError(f"candidate_readings[{index}] contains an empty pronunciation")
            rows.append(backend.KanaReading(pronunciation, pronunciation=pronunciation))
        candidates.append(rows)
        cursor = token.end
    if cursor != len(result.text):
        raise ValueError("uncovered text after the last token")
    return backend, segments, candidates


def convert_readings_nbest(
    result: AnalysisResult,
    converter: Any,
    *,
    candidate_readings: Sequence[Sequence[object]] | None = None,
    max_readings: int = 1,
) -> list[Any]:
    """Convert ordered Mecari candidates through g2pflow.

    ``candidate_readings`` is one ordered candidate list per spoken Mecari
    token. Strings and objects exposing ``pronunciation``, ``pron`` or ``kana``
    are accepted. The returned ``G2PWord.readings`` and ``G2PReading.paths``
    preserve g2pflow's candidate order. No score or probability is invented.

    With no candidates this is exactly the existing top-1 conversion. Candidate
    paths are opt-in and ``max_readings`` bounds the combinations materialized by
    g2pflow. Punctuation and silent tokens must be handled with
    :func:`convert_spans_nbest`.
    """
    if isinstance(max_readings, bool) or not isinstance(max_readings, int) or max_readings < 1:
        raise ValueError("max_readings must be a positive integer")
    _backend, segments, candidates = _prepare_readings(result, candidate_readings)
    words = list(converter.convert_readings(segments, candidates, max_readings=max_readings))
    if "".join(w.text for w in words) != result.text or any(not w.readings for w in words):
        raise ValueError("g2pflow did not cover all readings")
    return words


@dataclass(frozen=True)
class ConvertedCandidate:
    """One g2pflow rendering of one native N-best path.

    ``rank`` and ``score`` come from the native candidate. ``score`` remains a
    raw path score and is never converted into a confidence. Each native path
    is rendered separately so alternatives from different paths are never
    combined into a synthetic cross-product.
    """

    rank: int
    score: float | None
    words: tuple[Any, ...]


def convert_analysis_candidates(
    result: AnalysisResult,
    converter: Any,
    candidates: Sequence[AnalysisCandidate],
) -> list[ConvertedCandidate]:
    """Render concrete :meth:`Analyzer.analyze_nbest` paths independently.

    Every candidate must carry token spans and a pronunciation for each spoken
    token. Missing token payloads are rejected. The top-1 pronunciation from
    ``result`` is never used as a fallback, because doing so could silently
    fabricate a path that was not returned by Mecari.
    """
    if result.model.pron_type != "prons":
        raise ValueError("expected a pronunciation model")
    if not candidates:
        return []
    backend = import_module("g2pflow.converters.japanese")
    converted: list[ConvertedCandidate] = []
    for candidate in candidates:
        if not isinstance(candidate, AnalysisCandidate):
            raise TypeError("candidates must contain AnalysisCandidate values")
        if len(candidate.tokens) != len(result.tokens):
            raise ValueError("every candidate must contain one token payload per input token")
        segments = []
        rows = []
        cursor = 0
        for source, payload in zip(result.tokens, candidate.tokens, strict=True):
            start, end, surface = payload.get("start"), payload.get("end"), payload.get("surface")
            pron = payload.get("pron", payload.get("reading"))
            if (
                not isinstance(start, int)
                or not isinstance(end, int)
                or start != source.start
                or end != source.end
                or surface != source.surface
                or start != cursor
            ):
                raise ValueError("candidate token spans do not align with the source result")
            cursor = end
            if not source.pron:
                raise ValueError(
                    "candidate contains a silent token; use convert_analysis_candidates_spans"
                )
            if not isinstance(pron, str) or not pron:
                raise ValueError("candidate is missing a pronunciation for a spoken token")
            kana = _to_katakana(pron)
            segments.append(backend.KanaSegment(start, end, surface, kana, kana))
            rows.append([backend.KanaReading(kana, pronunciation=kana)])
        if cursor != len(result.text):
            raise ValueError("candidate token spans do not cover the input")
        words = tuple(converter.convert_readings(segments, rows, max_readings=1))
        if "".join(word.text for word in words) != result.text or any(
            not word.readings for word in words
        ):
            raise ValueError("g2pflow did not cover a native candidate path")
        converted.append(ConvertedCandidate(candidate.rank, candidate.score, words))
    return converted


def convert_readings(result: AnalysisResult, converter: Any) -> list[Any]:
    """Use a configured JapaneseKanaConverter without a second reading engine.

    Only continuous spoken Japanese spans are supported. Split punctuation
    and other silent tokens outside this adapter. Pass a pronunciation model
    and a local g2pflow kana dictionary matching the destination voice.
    """
    return convert_readings_nbest(result, converter)


@dataclass(frozen=True)
class ReadingSpan:
    start: int
    end: int
    text: str
    words: tuple[Any, ...]


def convert_spans_nbest(
    result: AnalysisResult,
    converter: Any,
    *,
    candidate_readings: Sequence[Sequence[object]] | None = None,
    max_readings: int = 1,
) -> list[ReadingSpan]:
    """Preserve punctuation, spaces and silent spans with an empty word sequence."""
    if isinstance(max_readings, bool) or not isinstance(max_readings, int) or max_readings < 1:
        raise ValueError("max_readings must be a positive integer")
    if result.model.pron_type != "prons":
        raise ValueError("expected a pronunciation model")
    backend = import_module("g2pflow.converters.japanese")
    if candidate_readings is not None and len(candidate_readings) != len(result.tokens):
        raise ValueError("candidate_readings must contain one list for every token")
    spans = []
    cursor = 0
    for token_index, t in enumerate(result.tokens):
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
            values = [kana] if candidate_readings is None else list(candidate_readings[token_index])
            if not values:
                raise ValueError("candidate_readings contains an empty pronunciation list")
            readings = [
                backend.KanaReading(
                    _to_katakana(_candidate_pronunciation(value)),
                    pronunciation=_to_katakana(_candidate_pronunciation(value)),
                )
                for value in values
            ]
            words = tuple(
                converter.convert_readings([segment], [readings], max_readings=max_readings)
            )
            if "".join(w.text for w in words) != t.surface or any(not w.readings for w in words):
                raise ValueError("g2pflow did not cover the token")
        spans.append(ReadingSpan(t.start, t.end, t.surface, words))
        cursor = t.end
    if cursor < len(result.text):
        spans.append(ReadingSpan(cursor, len(result.text), result.text[cursor:], ()))
    return spans


def convert_spans(result: AnalysisResult, converter: Any) -> list[ReadingSpan]:
    """Backward-compatible top-1 form of :func:`convert_spans_nbest`."""
    return convert_spans_nbest(result, converter)


def iter_spans_nbest(
    results: Iterable[AnalysisResult],
    converter: Any,
    *,
    candidate_readings: Iterable[Sequence[Sequence[object]]] | None = None,
    max_readings: int = 1,
) -> Iterator[list[ReadingSpan]]:
    """Convert a result stream while preserving ordered candidate paths."""
    rows = iter(candidate_readings) if candidate_readings is not None else None
    for result in results:
        yield convert_spans_nbest(
            result,
            converter,
            candidate_readings=None if rows is None else next(rows),
            max_readings=max_readings,
        )


def iter_spans(results: Iterable[AnalysisResult], converter: Any) -> Iterator[list[ReadingSpan]]:
    for result in results:
        yield convert_spans(result, converter)
