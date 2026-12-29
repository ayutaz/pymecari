"""Structured token-to-mora and token-to-phoneme mappings.

The native Mecari result gives token spans, but it does not give a character
alignment for every mora or phoneme.  This module therefore maps those output
units to their containing token span and labels that granularity explicitly.
It never presents a token span as an exact character alignment.

``start``/``end`` in :class:`TextSpan` are Python ``str`` (Unicode code point)
offsets.  ``byte_start``/``byte_end`` are UTF-8 byte offsets.  ``original``
spans refer to ``AnalysisResult.text`` and ``normalized`` spans refer to
``AnalysisResult.normalized_text``.
"""

from __future__ import annotations

import itertools
import operator
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, SupportsIndex, cast

from . import phonemes
from ._convert import _group_parts, _is_kana_mora
from .types import AnalysisResult

SpanGranularity = Literal["token", "aligned", "exact"]
GapKind = Literal["whitespace", "ignored", "pause"]

__all__ = [
    "AccentPhraseMapping",
    "AnalysisMapping",
    "GapMapping",
    "MoraMapping",
    "PhonemeMapping",
    "SpanGranularity",
    "TextSpan",
    "TokenMapping",
    "map_analysis",
]


@dataclass(frozen=True, slots=True)
class TextSpan:
    """A half-open span and its text in one coordinate space."""

    text: str
    start: int
    end: int
    byte_start: int
    byte_end: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "byte_start": self.byte_start,
            "byte_end": self.byte_end,
        }


@dataclass(frozen=True, slots=True)
class PhonemeMapping:
    """One phoneme mapped to its containing token.

    ``granularity="token"`` is intentional: Mecari does not expose an exact
    source-character boundary for this phoneme.  ``exact`` is kept as a
    forward-compatible flag and is always false here; a future aligner-backed
    implementation may provide a separate exact mapping.
    """

    token_index: int
    part_index: int
    mora_index: int
    phoneme_index: int
    value: str
    original: TextSpan
    normalized: TextSpan
    granularity: SpanGranularity = "token"
    exact: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "token_index": self.token_index,
            "part_index": self.part_index,
            "mora_index": self.mora_index,
            "phoneme_index": self.phoneme_index,
            "value": self.value,
            "original": self.original.to_dict(),
            "normalized": self.normalized.to_dict(),
            "granularity": self.granularity,
            "exact": self.exact,
        }


@dataclass(frozen=True, slots=True)
class MoraMapping:
    """One pronunciation mora mapped to its containing token."""

    token_index: int
    part_index: int
    mora_index: int
    value: str
    phonemes: tuple[PhonemeMapping, ...]
    original: TextSpan
    normalized: TextSpan
    granularity: SpanGranularity = "token"
    exact: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "token_index": self.token_index,
            "part_index": self.part_index,
            "mora_index": self.mora_index,
            "value": self.value,
            "phonemes": [p.to_dict() for p in self.phonemes],
            "original": self.original.to_dict(),
            "normalized": self.normalized.to_dict(),
            "granularity": self.granularity,
            "exact": self.exact,
        }


@dataclass(frozen=True, slots=True)
class GapMapping:
    """Text outside token output, or a token whose pronunciation emits none.

    ``kind="whitespace"`` denotes text between token spans or at the end of
    the input.  ``kind="ignored"`` denotes a non-whitespace uncovered span or
    a special pronunciation such as ``∅``. ``kind="pause"`` denotes a Mecari
    ``sil*``/``*`` pronunciation.  In :func:`phonemes.to_phonemes`, those
    pause parts become one ``pau`` separator, while ``∅`` emits no phoneme.
    A special pronunciation is represented by the token span because its
    source-character alignment is not available.
    """

    kind: GapKind
    text: str
    original: TextSpan | None
    normalized: TextSpan | None
    token_index: int | None = None
    part_index: int | None = None
    pron: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "original": None if self.original is None else self.original.to_dict(),
            "normalized": None if self.normalized is None else self.normalized.to_dict(),
            "token_index": self.token_index,
            "part_index": self.part_index,
            "pron": self.pron,
        }


@dataclass(frozen=True, slots=True)
class TokenMapping:
    """A token and all output units conservatively attached to its span."""

    token_index: int
    surface: str
    normalized_surface: str
    original: TextSpan
    normalized: TextSpan
    moras: tuple[MoraMapping, ...]

    @property
    def phonemes(self) -> tuple[PhonemeMapping, ...]:
        return tuple(p for m in self.moras for p in m.phonemes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "token_index": self.token_index,
            "surface": self.surface,
            "normalized_surface": self.normalized_surface,
            "original": self.original.to_dict(),
            "normalized": self.normalized.to_dict(),
            "moras": [m.to_dict() for m in self.moras],
            "phonemes": [p.to_dict() for p in self.phonemes],
        }


@dataclass(frozen=True, slots=True)
class AccentPhraseMapping:
    """Phrase envelope and half-open ranges into flattened moras and phonemes.

    The same token can contribute parts to multiple phrases. The text spans
    cover whole tokens and may overlap, while output ranges are disjoint.
    """

    original: TextSpan
    normalized: TextSpan
    token_indices: tuple[int, ...]
    pron: str
    accent_type: int | None
    mora_start: int
    mora_end: int
    phoneme_start: int
    phoneme_end: int
    nucleus_mora_index: int | None
    moras_match: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "original": self.original.to_dict(),
            "normalized": self.normalized.to_dict(),
            "token_indices": list(self.token_indices),
            "pron": self.pron,
            "accent_type": self.accent_type,
            "mora_start": self.mora_start,
            "mora_end": self.mora_end,
            "phoneme_start": self.phoneme_start,
            "phoneme_end": self.phoneme_end,
            "nucleus_mora_index": self.nucleus_mora_index,
            "moras_match": self.moras_match,
        }


@dataclass(frozen=True, slots=True)
class AnalysisMapping:
    """Structured mapping for one :class:`~pymecari.types.AnalysisResult`."""

    original_text: str
    normalized_text: str
    tokens: tuple[TokenMapping, ...]
    gaps: tuple[GapMapping, ...]
    accent_phrases: tuple[AccentPhraseMapping, ...] | None = None

    @property
    def moras(self) -> tuple[MoraMapping, ...]:
        return tuple(m for t in self.tokens for m in t.moras)

    @property
    def phonemes(self) -> tuple[PhonemeMapping, ...]:
        return tuple(p for t in self.tokens for p in t.phonemes)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "original_text": self.original_text,
            "normalized_text": self.normalized_text,
            "tokens": [t.to_dict() for t in self.tokens],
            "gaps": [g.to_dict() for g in self.gaps],
        }
        if self.accent_phrases is not None:
            data["accent_phrases"] = [p.to_dict() for p in self.accent_phrases]
        return data


@dataclass(frozen=True, slots=True)
class _TextIndex:
    """One linear UTF-8 prefix index for a result text."""

    text: str
    byte_offsets: tuple[int, ...]

    @classmethod
    def build(cls, text: str) -> _TextIndex:
        offsets = [0]
        for char in text:
            offsets.append(offsets[-1] + len(char.encode("utf-8")))
        return cls(text, tuple(offsets))

    def span(self, start: int, end: int) -> TextSpan:
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"invalid text span {start}:{end} for length {len(self.text)}")
        return TextSpan(
            text=self.text[start:end],
            start=start,
            end=end,
            byte_start=self.byte_offsets[start],
            byte_end=self.byte_offsets[end],
        )


def _offset(value: object, name: str) -> int:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be an integer, not bool")
    try:
        return operator.index(cast(SupportsIndex, value))
    except TypeError as exc:
        raise TypeError(f"{name} must be an integer, not {type(value).__name__}") from exc


def _gap_kind(original: TextSpan | None, normalized: TextSpan | None) -> GapKind:
    values = [s.text for s in (original, normalized) if s is not None]
    return (
        "whitespace"
        if values and all(not value or value.isspace() for value in values)
        else "ignored"
    )


def _special_kind(pron: str) -> GapKind:
    return "pause" if pron == "*" or pron.startswith("sil") else "ignored"


def _gap(
    original_text: _TextIndex,
    normalized_text: _TextIndex,
    original_bounds: tuple[int, int],
    normalized_bounds: tuple[int, int],
    *,
    token_index: int | None = None,
) -> GapMapping | None:
    original_start, original_end = original_bounds
    normalized_start, normalized_end = normalized_bounds
    original = original_text.span(original_start, original_end)
    normalized = normalized_text.span(normalized_start, normalized_end)
    if not original.text and not normalized.text:
        return None
    return GapMapping(
        kind=_gap_kind(original, normalized),
        text=original.text if original.text else normalized.text,
        original=original if original.text else None,
        normalized=normalized if normalized.text else None,
        token_index=token_index,
    )


def _part_moras(pron: str) -> list[str]:
    return phonemes.split_moras(pron)


def _aligned_mora_spans(  # noqa: PLR0912, PLR0915
    token: Any,
    original: TextSpan,
    normalized: TextSpan,
    aligner: Any | None,
    *,
    robust: bool,
) -> list[TextSpan | tuple[TextSpan, TextSpan] | None] | None:
    """Return conservative source spans for a token's pronunciation moras.

    PronAligner pairs a source chunk with a pronunciation chunk; it does not
    claim a boundary for every mora inside a chunk (``東`` -> ``とう`` is the
    common example).  Such moras therefore receive the aligned source chunk,
    with ``granularity="aligned"`` and ``exact=False``.  A failed alignment
    returns ``None`` and the caller keeps the token-level mapping.  Malformed
    explicit aligner output raises instead of silently producing coordinates.
    """
    if aligner is None or not token.pron or not token.surface:
        return None
    result = aligner.align(token.surface, token.pron, robust=robust)
    pairs = getattr(result, "pairs", None)
    aligned = getattr(result, "aligned", None)
    if pairs is None and isinstance(result, dict):
        raw_pairs = result.get("alignment")
        pairs = raw_pairs
        aligned = result.get("cost") is not None
    if pairs is None or aligned is None:
        raise TypeError("aligner.align() must return PronAlignment-compatible pairs and aligned")
    if not aligned:
        return None

    source_cursor = 0
    pron_cursor = 0
    ranges: list[tuple[int, int, int, int]] = []
    source_pieces: list[str] = []
    pron_pieces: list[str] = []
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:  # noqa: PLR2004
            raise ValueError("aligner returned a malformed alignment pair")
        source_piece, pron_piece = pair
        if not isinstance(source_piece, str) or not isinstance(pron_piece, str):
            raise TypeError("aligner alignment pairs must contain strings")
        if not source_piece and not pron_piece:
            raise ValueError("aligner returned an empty alignment pair")
        next_source = source_cursor + len(source_piece)
        next_pron = pron_cursor + len(pron_piece)
        ranges.append((source_cursor, next_source, pron_cursor, next_pron))
        source_pieces.append(source_piece)
        pron_pieces.append(pron_piece)
        source_cursor, pron_cursor = next_source, next_pron
    if (
        source_cursor != len(token.surface)
        or pron_cursor != len(token.pron)
        or "".join(source_pieces) != token.surface
        or "".join(pron_pieces) != token.pron
    ):
        raise ValueError("aligner alignment does not cover the token surface and pronunciation")

    out: list[TextSpan | tuple[TextSpan, TextSpan] | None] = []
    pron_offset = 0
    range_cursor = 0
    byte_offsets = _TextIndex.build(original.text).byte_offsets
    normalized_byte_offsets = _TextIndex.build(normalized.text).byte_offsets
    for part in token.pron_parts:
        if part.is_special:
            continue
        for mora in _part_moras(part.pron):
            start = pron_offset
            end = pron_offset + len(mora)
            pron_offset = end
            while range_cursor < len(ranges) and ranges[range_cursor][3] <= start:
                range_cursor += 1
            source_ranges: list[tuple[int, int]] = []
            range_index = range_cursor
            while range_index < len(ranges) and ranges[range_index][2] < end:
                source_start, source_end, pron_start, pron_end = ranges[range_index]
                if source_start != source_end and pron_start < end and start < pron_end:
                    source_ranges.append((source_start, source_end))
                range_index += 1
            if not source_ranges:
                out.append(None)
                continue
            source_start = min(s for s, _ in source_ranges)
            source_end = max(e for _, e in source_ranges)
            # A source insertion between two matching chunks makes the union
            # non-contiguous. Keep the conservative token span in that case.
            ordered_ranges = sorted(source_ranges)
            if any(
                next_start > current_end
                for (_, current_end), (next_start, _) in itertools.pairwise(ordered_ranges)
            ):
                out.append(None)
                continue
            local_start = source_start
            local_end = source_end
            mapped_original = TextSpan(
                text=original.text[local_start:local_end],
                start=original.start + local_start,
                end=original.start + local_end,
                byte_start=original.byte_start + byte_offsets[local_start],
                byte_end=original.byte_start + byte_offsets[local_end],
            )
            if token.surface == token.normalized_surface and len(token.surface) == len(
                normalized.text
            ):
                mapped_normalized = TextSpan(
                    text=normalized.text[local_start:local_end],
                    start=normalized.start + local_start,
                    end=normalized.start + local_end,
                    byte_start=normalized.byte_start + normalized_byte_offsets[local_start],
                    byte_end=normalized.byte_start + normalized_byte_offsets[local_end],
                )
                # The caller needs both coordinate spaces. Store the aligned
                # original span and attach the normalized counterpart below.
                mapped_original = TextSpan(
                    text=mapped_original.text,
                    start=mapped_original.start,
                    end=mapped_original.end,
                    byte_start=mapped_original.byte_start,
                    byte_end=mapped_original.byte_end,
                )
                out.append((mapped_original, mapped_normalized))
            else:
                out.append(mapped_original)
    return out


def _map_token(  # noqa: PLR0913, PLR0917
    token: Any,
    token_index: int,
    original: TextSpan,
    normalized: TextSpan,
    extended: bool,
    aligned_spans: list[TextSpan | tuple[TextSpan, TextSpan] | None] | None = None,
    previous_phoneme: str | None = None,
) -> tuple[TokenMapping, tuple[GapMapping, ...], str | None]:
    mapped_moras: list[MoraMapping] = []
    special_gaps: list[GapMapping] = []
    mora_index = 0
    for part_index, part in enumerate(token.pron_parts):
        if part.is_special:
            # A pause, unknown, or omitted pronunciation has no mora or
            # phoneme.  Keep a separate token-level record instead.
            special_gaps.append(
                GapMapping(
                    kind=_special_kind(part.pron),
                    text=token.surface,
                    original=original,
                    normalized=normalized,
                    token_index=token_index,
                    part_index=part_index,
                    pron=part.pron,
                )
            )
            if phonemes._is_pause_pron(part.pron):
                previous_phoneme = None
            continue
        for mora in _part_moras(part.pron):
            if mora == "ー":
                phoneme_values: tuple[str, ...] = (
                    (previous_phoneme,) if previous_phoneme not in (None, "pau") else ()
                )
            else:
                phoneme_values = tuple(phonemes.kana_to_phonemes(mora, extended=extended))
            aligned = aligned_spans[mora_index] if aligned_spans is not None else None
            mora_original: TextSpan | None
            mora_normalized: TextSpan | None
            if isinstance(aligned, tuple):
                mora_original, mora_normalized = aligned
            else:
                mora_original = aligned
                mora_normalized = None
            unit_original = mora_original or original
            unit_normalized = mora_normalized or normalized
            unit_granularity: SpanGranularity = "aligned" if mora_original else "token"
            phoneme_records = tuple(
                PhonemeMapping(
                    token_index=token_index,
                    part_index=part_index,
                    mora_index=mora_index,
                    phoneme_index=phoneme_index,
                    value=value,
                    original=unit_original,
                    normalized=unit_normalized,
                    granularity=unit_granularity,
                )
                for phoneme_index, value in enumerate(phoneme_values)
            )
            mapped_moras.append(
                MoraMapping(
                    token_index=token_index,
                    part_index=part_index,
                    mora_index=mora_index,
                    value=mora,
                    phonemes=phoneme_records,
                    original=unit_original,
                    normalized=unit_normalized,
                    granularity=unit_granularity,
                )
            )
            if phoneme_values:
                previous_phoneme = phoneme_values[-1]
            mora_index += 1

    return (
        TokenMapping(
            token_index=token_index,
            surface=token.surface,
            normalized_surface=token.normalized_surface,
            original=original,
            normalized=normalized,
            moras=tuple(mapped_moras),
        ),
        tuple(special_gaps),
        previous_phoneme,
    )


def _map_phrases(
    result: AnalysisResult,
    mapped: Sequence[TokenMapping],
    original: _TextIndex,
    normalized: _TextIndex,
) -> tuple[AccentPhraseMapping, ...]:
    if not result.accent_phrases:
        return ()

    # Use the converter's grouping with part ordinals instead of token indices.
    # One token can span two phrases, so slicing by token alone would count
    # the same moras twice. Special parts contribute zero output units.
    parts = []
    owners = []
    offsets = [0]
    moras: list[MoraMapping] = []
    phones = [0]
    for i, token in enumerate(result.tokens):
        counts = [0] * len(token.pron_parts)
        for mora in mapped[i].moras:
            counts[mora.part_index] += 1
            moras.append(mora)
            phones.append(phones[-1] + len(mora.phonemes))
        for part, count in zip(token.pron_parts, counts, strict=True):
            parts.append(part)
            owners.append(i)
            offsets.append(offsets[-1] + count)

    out = []
    groups = _group_parts(enumerate(parts))
    for phrase, group in zip(result.accent_phrases, groups, strict=True):
        first, last = owners[group.first], owners[group.last]
        if (
            phrase.token_indices != tuple(range(first, last + 1))
            or phrase.start != mapped[first].original.start
            or phrase.end != mapped[last].original.end
            or phrase.pron != "".join(group.prons)
            or phrase.moras != tuple(group.moras)
        ):
            raise ValueError("accent phrase does not match its token parts")
        start, end = offsets[group.first], offsets[group.last + 1]
        kana = [i for i in range(start, end) if _is_kana_mora(moras[i].value)]
        match = tuple(moras[i].value for i in kana) == phrase.moras
        accent = phrase.accent_type
        nucleus = kana[accent - 1] if match and accent and 0 < accent <= len(kana) else None
        out.append(
            AccentPhraseMapping(
                original=original.span(phrase.start, phrase.end),
                normalized=normalized.span(
                    mapped[first].normalized.start, mapped[last].normalized.end
                ),
                token_indices=phrase.token_indices,
                pron=phrase.pron,
                accent_type=accent,
                mora_start=start,
                mora_end=end,
                phoneme_start=phones[start],
                phoneme_end=phones[end],
                nucleus_mora_index=nucleus,
                moras_match=match,
            )
        )
    return tuple(out)


def map_analysis(
    result: Any,
    *,
    extended: bool = False,
    aligner: Any | None = None,
    robust: bool = False,
    include_accent: bool = False,
) -> AnalysisMapping:
    """Map an ``AnalysisResult`` to token, mora, phoneme and gap records.

    Every mora and phoneme receives its token's original and normalized span
    unless an explicit ``aligner`` is supplied.  A supplied
    :class:`~pymecari.PronAligner` may narrow a unit to a source chunk; these
    spans are labelled ``granularity="aligned"`` and remain ``exact=False``
    when one source character covers multiple pronunciation moras.  The
    aligner is never created or downloaded by this function.  ``robust`` is
    passed only to that explicit aligner.

    With ``include_accent=True``, map accent phrases to the flattened mora
    and phoneme sequences. Text spans cover whole tokens. Without this
    option the serialized mapping retains its original fields.

    A ``TypeError`` is raised for objects without the result fields used here;
    ``ValueError`` is raised when a supplied span is inconsistent with either
    result text.  This avoids silently producing incorrect coordinates.
    """

    try:
        original_text = result.text
        normalized_text = result.normalized_text
        source_tokens: Sequence[Any] = result.tokens
    except AttributeError as exc:
        raise TypeError("result must provide text, normalized_text and tokens") from exc
    if not isinstance(original_text, str) or not isinstance(normalized_text, str):
        raise TypeError("result text and normalized_text must be str")
    original_index = _TextIndex.build(original_text)
    normalized_index = _TextIndex.build(normalized_text)
    # A long mark can begin a token. Only an actual pause resets the preceding phone.
    previous_phoneme: str | None = None

    mapped_tokens: list[TokenMapping] = []
    gaps: list[GapMapping] = []
    previous_original_end = 0
    previous_normalized_end = 0
    for token_index, token in enumerate(source_tokens):
        original_start = _offset(token.start, f"token[{token_index}].start")
        original_end = _offset(token.end, f"token[{token_index}].end")
        normalized_start = _offset(token.norm_start, f"token[{token_index}].norm_start")
        normalized_end = _offset(token.norm_end, f"token[{token_index}].norm_end")
        if original_start < previous_original_end:
            raise ValueError(f"token[{token_index}] original spans overlap")
        if normalized_start < previous_normalized_end:
            raise ValueError(f"token[{token_index}] normalized spans overlap")
        original = original_index.span(original_start, original_end)
        normalized = normalized_index.span(normalized_start, normalized_end)
        if original.text != token.surface or normalized.text != token.normalized_surface:
            raise ValueError(f"token[{token_index}] spans do not match its surface")

        gap = _gap(
            original_index,
            normalized_index,
            (previous_original_end, original.start),
            (previous_normalized_end, normalized.start),
            token_index=token_index,
        )
        if gap is not None:
            gaps.append(gap)

        aligned_spans = _aligned_mora_spans(token, original, normalized, aligner, robust=robust)
        mapped_token, special_gaps, previous_phoneme = _map_token(
            token,
            token_index,
            original,
            normalized,
            extended,
            aligned_spans,
            previous_phoneme,
        )
        mapped_tokens.append(mapped_token)
        gaps.extend(special_gaps)
        previous_original_end = original.end
        previous_normalized_end = normalized.end

    trailing_original_start = previous_original_end
    trailing_normalized_start = previous_normalized_end
    trailing = _gap(
        original_index,
        normalized_index,
        (trailing_original_start, len(original_text)),
        (trailing_normalized_start, len(normalized_text)),
    )
    if trailing is not None:
        gaps.append(trailing)

    return AnalysisMapping(
        original_text=original_text,
        normalized_text=normalized_text,
        tokens=tuple(mapped_tokens),
        gaps=tuple(gaps),
        accent_phrases=(
            _map_phrases(result, mapped_tokens, original_index, normalized_index)
            if include_accent
            else None
        ),
    )
