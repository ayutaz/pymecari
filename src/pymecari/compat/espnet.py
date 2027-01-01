"""Vocabulary-checked phone sequences for an ESPnet text frontend."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from ..tts import check_inventory, speech_features
from ..types import AnalysisResult


@dataclass(frozen=True)
class SequenceFeatures:
    phones: tuple[str, ...]
    tones: tuple[int | None, ...]


def frontend(
    result: AnalysisResult,
    vocabulary: Collection[str],
    *,
    pause: str | None = "pau",
    start: str | None = None,
    end: str | None = None,
) -> SequenceFeatures:
    """Keep unknown pitch, pauses and optional boundary symbols unvoiced."""
    speech = speech_features(result)
    phones = []
    tones: list[int | None] = []
    if start:
        phones.append(start)
        tones.append(None)
    pauses = set(speech.pause_before)
    for i, (phone, high) in enumerate(zip(speech.phones, speech.high, strict=True)):
        if pause and i in pauses:
            phones.append(pause)
            tones.append(None)
        phones.append(phone)
        tones.append(None if high is None else int(high))
    if end:
        phones.append(end)
        tones.append(None)
    missing = check_inventory(phones, vocabulary)
    if missing:
        raise ValueError(f"missing vocabulary entries: {missing}")
    return SequenceFeatures(tuple(phones), tuple(tones))
