"""Small, explicit IPA rendering for Mecari/OpenJTalk-style phones.

This is a display/transcription helper.  It does not claim to infer phonetic
detail that Mecari does not predict, such as duration, place assimilation or
vowel devoicing.  Unknown phone symbols raise by default so a caller cannot
silently publish a partial IPA transcription.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, cast

_PHONE_TO_IPA = {
    "a": "a",
    "i": "i",
    "u": "ɯ",
    "e": "e",
    "o": "o",
    "A": "ḁ",
    "I": "i̥",
    "U": "ɯ̥",
    "E": "e̥",
    "O": "o̥",
    "N": "ɴ",
    "N_m": "m",
    "N_n": "n",
    "N_ng": "ŋ",
    "N_uvular": "ɴ",
    "cl": "ʔ",
    "pau": "‖",
    "k": "k",
    "ky": "kʲ",
    "kw": "kʷ",
    "g": "ɡ",
    "gy": "ɡʲ",
    "gw": "ɡʷ",
    "s": "s",
    "sh": "ɕ",
    "z": "z",
    "j": "dʑ",
    "t": "t",
    "ty": "tʲ",
    "ch": "tɕ",
    "ts": "ts",
    "d": "d",
    "dy": "dʲ",
    "n": "n",
    "ny": "nʲ",
    "h": "h",
    "hy": "ç",
    "f": "ɸ",
    "fy": "ɸʲ",
    "m": "m",
    "my": "mʲ",
    "y": "j",
    "r": "ɾ",
    "ry": "ɾʲ",
    "w": "w",
    "v": "v",
    "p": "p",
    "py": "pʲ",
    "b": "b",
    "by": "bʲ",
}


def phone_to_ipa(phone: str) -> str:
    """Convert one known Mecari/OpenJTalk phone to a broad IPA symbol."""

    try:
        return _PHONE_TO_IPA[phone]
    except KeyError as exc:
        raise ValueError(f"unknown phone for IPA conversion: {phone!r}") from exc


def to_ipa(
    value: object,
    *,
    n_variants: bool = True,
    devoice: bool = False,
    extended: bool = False,
    separator: str | None = None,
) -> list[str] | str:
    """Render an analysis result or phone sequence in broad IPA.

    ``value`` may be an ``AnalysisResult``-shaped object or an iterable of
    phone strings.  A list is returned by default, like ``to_phonemes``. Pass
    ``separator`` to receive one display string. ``extended`` is accepted for
    symmetry with :func:`pymecari.phonemes.to_phonemes`; it is only meaningful when ``value``
    is an analysis result.
    """

    if hasattr(value, "tokens") and hasattr(value, "has_pitch_accent"):
        from .phonemes import to_phonemes  # noqa: PLC0415

        phones = to_phonemes(
            cast(Any, value), n_variants=n_variants, devoice=devoice, extended=extended
        )
        rendered = [phone_to_ipa(phone) for phone in phones]
        return rendered if separator is None else separator.join(rendered)
    if isinstance(value, (str, bytes)):
        raise TypeError("IPA input must be an analysis result or an iterable of phone strings")
    try:
        phones = list(cast(Iterable[str], value))
    except TypeError as exc:
        raise TypeError(
            "IPA input must be an analysis result or an iterable of phone strings"
        ) from exc
    if not all(isinstance(phone, str) for phone in phones):
        raise TypeError("phone sequences must contain only strings")
    rendered = [phone_to_ipa(phone) for phone in phones]
    return rendered if separator is None else separator.join(rendered)


__all__ = ["phone_to_ipa", "to_ipa"]
