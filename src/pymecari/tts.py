"""Token-level TTS inputs without synthesis dependencies."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby

from .ipa import to_ipa
from .mapping import AnalysisMapping, map_analysis
from .phonemes import mora_prosody, to_phonemes
from .types import AnalysisResult

__all__ = [
    "Frontend",
    "SpeechFeatures",
    "StyleBertVITS2Features",
    "check_inventory",
    "frontend",
    "speech_features",
    "style_bert_vits2_features",
    "to_style_bert_vits2",
    "token_overlaps",
]

_SPAN_SIZE = 2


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


@dataclass(frozen=True, slots=True)
class StyleBertVITS2Features:
    """Strict ``phones / tones / word2ph`` inputs for Style-Bert-VITS2.

    ``word2ph`` is indexed by caller-provided BERT token spans.  The spans are
    never inferred from Mecari tokens because a token may cover multiple
    characters or be split differently by a BERT tokenizer.
    """

    phones: tuple[str, ...]
    tones: tuple[int, ...]
    word2ph: tuple[int, ...]


def style_bert_vits2_features(
    result: AnalysisResult,
    bert_spans: Sequence[tuple[int, int]],
    *,
    extended: bool = False,
) -> StyleBertVITS2Features:
    """Create Style-Bert-VITS2 arrays from explicit BERT token spans.

    ``bert_spans`` contains half-open Python character ranges in the original
    input.  Supplying tokenizer pieces without ranges is rejected, since
    distributing phones across guessed subwords changes the alignment.  An
    unknown pitch value also fails instead of being silently mapped to low.
    """

    if not bert_spans:
        raise ValueError("bert_spans must contain at least one token span")
    features = speech_features(result, extended=extended)
    limit = len(features.mapping.original_text)
    previous = 0
    for span in bert_spans:
        if (
            not isinstance(span, (tuple, list))
            or len(span) != _SPAN_SIZE
            or type(span[0]) is not int
            or type(span[1]) is not int
            or not previous <= span[0] < span[1] <= limit
        ):
            raise ValueError("bert_spans must be ordered, non-overlapping character spans")
        previous = span[1]
    if any(value is None for value in features.high):
        raise ValueError("Style-Bert-VITS2 tones require known pitch for every phone")
    word2ph = features.counts_for_spans(bert_spans)
    tones = tuple(1 if value else 0 for value in features.high)
    return StyleBertVITS2Features(features.phones, tones, word2ph)


# Short alias used by examples and downstream adapters.
to_style_bert_vits2 = style_bert_vits2_features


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


def check_inventory(symbols: Sequence[str], vocabulary: Collection[str]) -> tuple[str, ...]:
    """List missing symbols once in order (also accepts a phoneme ID map).

    Pass already converted symbols for the target voice, including any
    boundary markers. Never discard or replace an unknown symbol.
    """
    if isinstance(symbols, str) or isinstance(vocabulary, str):
        raise TypeError("pass separate symbols, not a joined string")
    known = set(vocabulary)
    return tuple(dict.fromkeys(s for s in symbols if s not in known))


@dataclass(frozen=True, slots=True)
class Frontend:
    """Speech features and vocabulary checks for the same input."""

    speech: SpeechFeatures
    phones: tuple[str, ...]
    ipa: tuple[str, ...]
    missing: dict[str, tuple[str, ...]]
    phrases: tuple[dict[str, object], ...]


def frontend(
    result: AnalysisResult,
    inventories: Mapping[str, Collection[str]],
    *,
    devoice: bool = False,
    extended: bool = False,
) -> Frontend:
    """Compare voice inventories and expose untimed mora structure for synthesis adapters.

    Inventory checks include pauses and any requested devoicing. Pitch arrays
    refer to speech.phones without pause tokens. No durations are predicted.
    """
    speech = speech_features(result, extended=extended)
    phones = tuple(to_phonemes(result, devoice=devoice, extended=extended))
    missing = {name: check_inventory(phones, inventory) for name, inventory in inventories.items()}
    phrases: list[dict[str, object]] = []
    for _, group in groupby(mora_prosody(result, extended=extended), key=lambda m: m.phrase_index):
        items = list(group)
        moras = []
        for m in items:
            if not m.phonemes:
                raise ValueError("empty mora")
            moras.append(
                dict(
                    text=m.mora,
                    consonant="".join(m.phonemes[:-1]) or None,
                    vowel=m.phonemes[-1],
                    high=m.high,
                )
            )
        phrases.append(
            dict(moras=moras, accent_type=items[0].accent_type, pause_before=items[0].pause_before)
        )
    return Frontend(
        speech,
        phones,
        tuple(to_ipa(phones, long_vowels=True, assimilate=True)),
        missing,
        tuple(phrases),
    )


def token_overlaps(
    result: AnalysisResult, spans: Sequence[tuple[int, int]]
) -> list[tuple[tuple[int, ...], bool]]:
    """Map subwords to overlapping spoken token indices. Flag ambiguous split tokens."""
    speech = speech_features(result)
    previous = 0
    output = []
    tokens = [t for t in speech.mapping.tokens if t.phonemes]
    cursor = 0
    for start, end in spans:
        if (
            type(start) is not int
            or type(end) is not int
            or not previous <= start < end <= len(speech.mapping.original_text)
        ):
            raise ValueError("expected ordered original text spans")
        while cursor < len(tokens) and tokens[cursor].original.end <= start:
            cursor += 1
        after = cursor
        while after < len(tokens) and tokens[after].original.start < end:
            after += 1
        overlapping = tokens[cursor:after]
        output.append(
            (
                tuple(t.token_index for t in overlapping),
                any(t.original.start < start or t.original.end > end for t in overlapping),
            )
        )
        previous = end
    return output
