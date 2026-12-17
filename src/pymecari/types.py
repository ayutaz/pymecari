"""Result types (frozen, slotted dataclasses). Every type has ``to_dict()``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "AccentPhrase",
    "AnalysisResult",
    "ModelInfo",
    "PronAlignment",
    "PronPart",
    "ReadingOverride",
    "Token",
]


@dataclass(frozen=True, slots=True)
class PronPart:
    """One pronunciation part of a token.

    ``pron`` is hiragana for every model (readings models give readings such as
    ``とうきょう``/``は``, prons models pronunciations such as ``とーきょー``/``わ``).

    ``accent_type`` is the down-pitch (accent nucleus) mora position *within this
    part*, 1-based; ``0`` means the pitch does not fall inside this part. It is
    ``None`` when the part carries no accent information (``has_accent`` is
    False: models without pitch accent, special parts such as pauses). Use
    :attr:`AnalysisResult.accent_phrases` for phrase-level accent types.
    """

    pron: str
    moras: tuple[str, ...]
    is_special: bool
    is_foreign_script: bool
    has_accent: bool
    phrase_start: bool
    accent_type: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pron": self.pron,
            "moras": list(self.moras),
            "is_special": self.is_special,
            "is_foreign_script": self.is_foreign_script,
            "has_accent": self.has_accent,
            "phrase_start": self.phrase_start,
            "accent_type": self.accent_type,
        }


@dataclass(frozen=True, slots=True)
class Token:
    """A token.

    ``start``/``end`` are ``str`` (code point) offsets in the original text and
    ``byte_start``/``byte_end`` UTF-8 byte offsets in it. ``norm_*`` are the same
    offsets in :attr:`AnalysisResult.normalized_text`.
    """

    surface: str
    normalized_surface: str
    leading_whitespace: str
    start: int
    end: int
    byte_start: int
    byte_end: int
    norm_start: int
    norm_end: int
    norm_byte_start: int
    norm_byte_end: int
    is_semiotic: bool
    semiotic_type: str | None
    pron_parts: tuple[PronPart, ...]

    @property
    def pron(self) -> str:
        """Concatenation of the non-special part pronunciations."""
        return "".join(p.pron for p in self.pron_parts if not p.is_special)

    @property
    def moras(self) -> tuple[str, ...]:
        """Moras of the non-special parts."""
        return tuple(m for p in self.pron_parts if not p.is_special for m in p.moras)

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "normalized_surface": self.normalized_surface,
            "leading_whitespace": self.leading_whitespace,
            "start": self.start,
            "end": self.end,
            "byte_start": self.byte_start,
            "byte_end": self.byte_end,
            "norm_start": self.norm_start,
            "norm_end": self.norm_end,
            "norm_byte_start": self.norm_byte_start,
            "norm_byte_end": self.norm_byte_end,
            "is_semiotic": self.is_semiotic,
            "semiotic_type": self.semiotic_type,
            "pron": self.pron,
            "pron_parts": [p.to_dict() for p in self.pron_parts],
        }


@dataclass(frozen=True, slots=True)
class AccentPhrase:
    """An accent phrase.

    ``accent_type`` is the accent nucleus as a 1-based mora index in the phrase
    (the last high mora before the fall), ``0`` for heiban (flat, no fall), and
    ``None`` when the accent is unknown: no part of the phrase has accent
    information, or a part without it (e.g. a word over upstream's accent
    limit) comes before the nucleus.
    ``start``/``end`` are ``str`` offsets in the original text covering the
    tokens in ``token_indices``.
    """

    text: str
    pron: str
    moras: tuple[str, ...]
    accent_type: int | None
    start: int
    end: int
    token_indices: tuple[int, ...]

    @property
    def mora_count(self) -> int:
        return len(self.moras)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "pron": self.pron,
            "moras": list(self.moras),
            "accent_type": self.accent_type,
            "start": self.start,
            "end": self.end,
            "token_indices": list(self.token_indices),
        }


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """The model an analyzer uses."""

    name: str
    release: str
    sha256: str | None
    path: str | None
    pron_type: str
    has_pitch_accent: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "release": self.release,
            "sha256": self.sha256,
            "path": self.path,
            "pron_type": self.pron_type,
            "has_pitch_accent": self.has_pitch_accent,
        }


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Result of analyzing one text.

    ``accent_phrases`` is ``()`` when the model has no pitch accent.
    """

    text: str
    normalized_text: str
    tokens: tuple[Token, ...]
    trailing_whitespace: str
    has_pitch_accent: bool
    model: ModelInfo
    accent_phrases: tuple[AccentPhrase, ...] = field(default=())

    @property
    def pron(self) -> str:
        """Reading (readings models) or pronunciation (prons models) of the whole text."""
        return "".join(t.pron for t in self.tokens)

    @property
    def moras(self) -> tuple[str, ...]:
        return tuple(m for t in self.tokens for m in t.moras)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "normalized_text": self.normalized_text,
            "pron": self.pron,
            "has_pitch_accent": self.has_pitch_accent,
            "trailing_whitespace": self.trailing_whitespace,
            "model": self.model.to_dict(),
            "tokens": [t.to_dict() for t in self.tokens],
            "accent_phrases": [p.to_dict() for p in self.accent_phrases],
        }

    def to_json(self, **kwargs: Any) -> str:
        """JSON string of :meth:`to_dict` (``ensure_ascii=False`` by default)."""
        kwargs.setdefault("ensure_ascii", False)
        return json.dumps(self.to_dict(), **kwargs)


@dataclass(frozen=True, slots=True)
class ReadingOverride:
    """A pronunciation forced on ``text[start:end]`` (``str`` offsets).

    ``pron`` is hiragana: the reading for ``readings*`` models, the
    pronunciation (e.g. ``わ`` for the particle は, ``ー`` for long vowels) for
    ``prons*`` models. ``accent_type`` (pitch models only) is the accent nucleus
    as a 1-based mora index in ``pron``, ``0`` for heiban (flat), or ``None`` to
    let the model predict it. Whitespace at either end of the span is ignored.
    See :meth:`pymecari.Analyzer.analyze_with`.
    """

    start: int
    end: int
    pron: str
    accent_type: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "pron": self.pron,
            "accent_type": self.accent_type,
        }


@dataclass(frozen=True, slots=True)
class PronAlignment:
    """Character-level alignment of ``surface`` and ``pron`` (:class:`pymecari.PronAligner`).

    ``pairs`` joined give back ``surface`` and ``pron``. ``cost`` is the
    aligner's cost (smaller is better), or ``None`` when no alignment was found
    (then ``pairs`` is the whole input as one pair).
    """

    surface: str
    pron: str
    pairs: tuple[tuple[str, str], ...]
    cost: int | None

    @property
    def aligned(self) -> bool:
        return self.cost is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "pron": self.pron,
            "pairs": [list(p) for p in self.pairs],
            "cost": self.cost,
        }
