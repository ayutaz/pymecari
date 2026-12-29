"""Token-level TTS inputs without synthesis dependencies."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .mapping import AnalysisMapping, map_analysis
from .phonemes import mora_prosody
from .types import AnalysisResult


@dataclass(frozen=True, slots=True)
class SpeechFeatures:
    """Phone and pitch arrays for the same tokenization.

    word2ph counts speech phones per Mecari token, including zero for
    silent tokens. Pauses are separate phone offsets. High pitch is None
    where the model did not supply enough information.
    """

    mapping: AnalysisMapping
    phones: tuple[str, ...]
    high: tuple[bool | None, ...]
    word2ph: tuple[int, ...]
    pause_before: tuple[int, ...]

    def counts_for_spans(self, spans: Sequence[tuple[int, int]]) -> tuple[int, ...]:
        """Group whole spoken tokens into nonoverlapping original character spans.

        Reject any split, omission or reordering of a spoken token. Never
        distribute phones evenly over characters or guess subword boundaries.
        """
        limit = len(self.mapping.original_text)
        previous = 0
        for start, end in spans:
            if (
                type(start) is not int
                or type(end) is not int
                or not previous <= start < end <= limit
            ):
                raise ValueError("expected ordered non-overlapping original character spans")
            previous = end
        counts = [0] * len(spans)
        index = 0
        for token, count in zip(self.mapping.tokens, self.word2ph, strict=True):
            if not count:
                continue
            source = token.original
            while index < len(spans) and spans[index][1] <= source.start:
                index += 1
            if index == len(spans) or not (
                spans[index][0] <= source.start < source.end <= spans[index][1]
            ):
                raise ValueError(f"span boundary splits or omits spoken token {token.token_index}")
            counts[index] += count
        return tuple(counts)


def speech_features(result: AnalysisResult, *, extended: bool = False) -> SpeechFeatures:
    """Map a prons_pitch analysis to speech phones and per-phone pitch.

    No implicit boundary symbols or pause phones are inserted.
    """
    if result.model.pron_type != "prons" or not result.has_pitch_accent:
        raise ValueError("speech_features requires a prons_pitch result")
    mapping = map_analysis(result, extended=extended, include_accent=True)
    moras = mora_prosody(result, extended=extended)
    phones = tuple(phone.value for phone in mapping.phonemes)
    high: list[bool | None] = []
    pauses: list[int] = []
    for mora, mapped in zip(moras, mapping.moras, strict=True):
        if mora.phonemes != tuple(phone.value for phone in mapped.phonemes):
            raise ValueError("inconsistent phone alignment between prosody and mapping")
        if mora.pause_before:
            pauses.append(len(high))
        high.extend([mora.high] * len(mora.phonemes))
    if mapping.accent_phrases is None or any(
        not phrase.moras_match for phrase in mapping.accent_phrases
    ):
        raise ValueError("inconsistent accent phrase alignment")
    counts = tuple(len(t.phonemes) for t in mapping.tokens)
    if len(phones) != len(high) or sum(counts) != len(phones):
        raise ValueError("inconsistent phone counts")
    return SpeechFeatures(mapping, phones, tuple(high), counts, tuple(pauses))
