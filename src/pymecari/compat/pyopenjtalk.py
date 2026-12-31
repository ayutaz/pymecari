"""Opt-in output shapes for pyopenjtalk callers. Uses only pymecari."""

from __future__ import annotations

import csv
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, overload

from .. import Analyzer, UserDictionary, analyze
from ..phonemes import _to_katakana, split_moras, to_phonemes
from ..types import AnalysisResult

_CSV_FIELDS = 15


@overload
def g2p(text: str, kana: bool = False, join: Literal[True] = True) -> str: ...


@overload
def g2p(text: str, kana: bool, join: Literal[False]) -> list[str]: ...


@overload
def g2p(text: str, kana: bool = False, *, join: Literal[False]) -> list[str]: ...


@overload
def g2p(text: str, kana: bool = False, join: bool = True) -> str | list[str]: ...


def g2p(text: str, kana: bool = False, join: bool = True) -> str | list[str]:
    """Return phones or katakana in Mecari token order, optionally joined.

    Kana mode retains punctuation. Phone mode uses Mecari pauses and the
    existing rule-based devoicing heuristic. Segmentation, pauses and
    pronunciation can differ from Open JTalk.
    """
    if not isinstance(text, str):
        raise TypeError("text must be str")
    if not text.strip():
        return "" if join else []
    return _render(analyze(text, model="prons_pitch"), kana, join, True, "pau")


def _render(
    result: AnalysisResult, kana: bool, join: bool, devoice: bool, pause: str | None
) -> str | list[str]:
    if kana:
        values = []
        for token in result.tokens:
            if token.pron:
                values.append(_to_katakana(token.pron))
            elif token.surface and all(
                unicodedata.category(c).startswith("P") for c in token.surface
            ):
                values.append(token.surface)
    else:
        values = []
        for phone in to_phonemes(result, devoice=devoice):
            if phone != "pau":
                values.append(phone)
            elif pause:
                values.append(pause)
    return ("" if kana else " ").join(values) if join else values


@dataclass(frozen=True)
class DictionaryImport:
    """An in-memory preview. Call dictionary.save() explicitly after review."""

    dictionary: UserDictionary
    accepted: int
    warnings: tuple[str, ...]


def _entry(fields: list[str]) -> tuple[str, str, int]:
    if len(fields) != _CSV_FIELDS:
        raise ValueError("expected 15 Open JTalk CSV fields")
    for value in fields[1:4]:
        if value and not re.fullmatch(r"-?[0-9]+", value):
            raise ValueError("invalid context ID or cost")
    match = re.fullmatch(r"([0-9]+)/([0-9]+)", fields[13])
    if not match:
        raise ValueError("expected a single accent/mora count")
    accent, count = map(int, match.groups())
    kana = fields[12]
    if not re.fullmatch("[ァ-ヶー]+", kana):
        raise ValueError("expected full-width katakana pronunciation")
    if count != len(split_moras(kana)) or accent > count:
        raise ValueError("accent or mora count does not match pronunciation")
    pron = "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in kana)
    return fields[0], pron, accent


def import_user_dictionary(path: str | Path) -> DictionaryImport:
    """Validate a UTF-8 Open JTalk CSV and preview its pronunciation overrides.

    Reject duplicate surfaces. Never infer lexical priority from Open JTalk
    costs or overwrite a dictionary. Compiled dictionaries are unsupported.
    """
    source = Path(path)
    if source.suffix.lower() != ".csv":
        raise ValueError("expected Open JTalk CSV source, not a compiled dictionary")
    dictionary = UserDictionary()
    seen: set[str] = set()
    warnings = [
        "Only surface, pronunciation and accent are imported. Context IDs, cost, "
        "part of speech, inflection, lemma, reading and chaining are omitted."
    ]
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            for fields in reader:
                surface, pron, accent = _entry(fields)
                if surface in seen:
                    raise ValueError("duplicate surface, resolve priority before import")
                dictionary.add(surface, pron, accent)
                seen.add(surface)
                if fields[11] != fields[12]:
                    warnings.append(f"line {reader.line_num}: pronunciation differs from reading")
        except (csv.Error, ValueError) as exc:
            raise ValueError(f"line {reader.line_num}: {exc}") from exc
    if not seen:
        raise ValueError("empty dictionary")
    return DictionaryImport(dictionary, len(seen), tuple(warnings))


def g2p_batch(  # noqa: PLR0913
    texts: Iterable[str],
    *,
    kana: bool = False,
    join: bool = True,
    devoice: bool = True,
    pause: str | None = "pau",
    dictionary: UserDictionary | None = None,
) -> list[str | list[str]]:
    """Render a batch, optionally using a reviewed CSV import and custom pause."""
    items = list(texts)
    if not all(isinstance(x, str) for x in items):
        raise TypeError("expected text strings")
    with Analyzer("prons_pitch") as reader:
        spoken = iter(reader.analyze_batch([x for x in items if x.strip()]))
        outputs: list[str | list[str]] = []
        for text in items:
            if not text.strip():
                outputs.append("" if join else [])
                continue
            result = next(spoken)
            if dictionary is not None:
                result = reader._analyze_with(text, result, dictionary=dictionary)
            outputs.append(_render(result, kana, join, devoice, pause))
        return outputs
