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


def _render(
    phones: list[str], separator: str | None, long_vowels: bool, assimilate: bool
) -> list[str] | str:
    rendered: list[str] = []
    for index, original in enumerate(phones):
        phone = original
        if assimilate and phone == "N" and index + 1 < len(phones):
            next_phone = phones[index + 1]
            if next_phone in {"p", "py", "b", "by", "m", "my"}:
                phone = "N_m"
            elif next_phone in {"k", "ky", "kw", "g", "gy", "gw"}:
                phone = "N_ng"
            elif next_phone in {"n", "ny", "t", "ty", "d", "dy", "ts"}:
                phone = "N_n"
        symbol = phone_to_ipa(phone)
        if (
            long_vowels
            and phone in {"a", "i", "u", "e", "o"}
            and rendered
            and rendered[-1] == symbol
        ):
            rendered[-1] += "ː"
            continue
        if (
            rendered
            and rendered[-1] == "ʔ"
            and phone
            in {
                "k",
                "ky",
                "kw",
                "g",
                "gy",
                "gw",
                "s",
                "sh",
                "z",
                "j",
                "t",
                "ty",
                "ch",
                "ts",
                "d",
                "dy",
                "h",
                "hy",
                "f",
                "fy",
                "p",
                "py",
                "b",
                "by",
                "v",
            }
        ):
            # Geminate the closure of an affricate, not its release.
            rendered[-1] = (
                symbol[0] + "ː" + symbol[1:] if phone in {"ch", "ts", "j"} else symbol + "ː"
            )
        else:
            rendered.append(symbol)
    return rendered if separator is None else separator.join(rendered)


def to_ipa(  # noqa: PLR0913
    value: object,
    *,
    n_variants: bool = True,
    devoice: bool = False,
    extended: bool = False,
    separator: str | None = None,
    long_vowels: bool = False,
    assimilate: bool = False,
) -> list[str] | str:
    """Render an analysis result or phone sequence in broad IPA.

    ``value`` may be an ``AnalysisResult``-shaped object or an iterable of
    phone strings.  A list is returned by default, like ``to_phonemes``. Pass
    ``separator`` to receive one display string. ``extended`` is accepted for
    symmetry with :func:`pymecari.phonemes.to_phonemes`; it is only meaningful when ``value``
    is an analysis result. A closure followed by an obstruent is rendered
    together with that consonant as one geminate. Other closures use ʔ.
    long_vowels joins adjacent identical oral vowels, including across word
    boundaries. assimilate applies a place heuristic to an unmarked nasal.
    """

    if hasattr(value, "tokens") and hasattr(value, "has_pitch_accent"):
        from .phonemes import to_phonemes  # noqa: PLC0415

        phones = to_phonemes(
            cast(Any, value), n_variants=n_variants, devoice=devoice, extended=extended
        )
        return _render(phones, separator, long_vowels, assimilate)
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
    return _render(phones, separator, long_vowels, assimilate)


__all__ = ["phone_to_ipa", "to_ipa"]
