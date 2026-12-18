"""pymecari.phonemes on real prons_pitch output (accent-information edge cases)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer

pytestmark = pytest.mark.model("prons_pitch")

# Over upstream's accent limit (31 moras): the part comes back with has_accent false.
LONG_WORD = "Antidisestablishmentarianismantidisestablishmentarianism"


def sp(s: str) -> list[str]:
    return s.split()


def test_word_over_accent_limit_is_unknown(get_analyzer: Callable[[str], Analyzer]) -> None:
    from pymecari.phonemes import mora_prosody, to_prosody_symbols

    result = get_analyzer("prons_pitch").analyze(LONG_WORD)
    parts = [p for t in result.tokens for p in t.pron_parts if not p.is_special]
    assert parts
    assert not any(p.has_accent for p in parts)
    assert [p.accent_type for p in result.accent_phrases] == [None]
    moras = mora_prosody(result)
    assert {m.accent_type for m in moras} == {None}
    assert {m.high for m in moras} == {None}
    symbols = to_prosody_symbols(result)
    assert "[" not in symbols
    assert "]" not in symbols


def test_mixed_phrase_without_nucleus_before_unknown_part_is_unknown(
    get_analyzer: Callable[[str], Analyzer],
) -> None:
    from pymecari.phonemes import mora_prosody, to_prosody_symbols

    result = get_analyzer("prons_pitch").analyze(f"これは{LONG_WORD}です")
    parts = [p for t in result.tokens for p in t.pron_parts if not p.is_special]
    if all(p.has_accent for p in parts) or len(result.accent_phrases) != 1:
        pytest.skip("the model no longer gives one phrase with a part without accent")
    (phrase,) = result.accent_phrases
    assert phrase.accent_type is None
    assert {m.accent_type for m in mora_prosody(result)} == {None}
    symbols = to_prosody_symbols(result)
    assert symbols[:3] == ["^", "k", "o"]
    assert "[" not in symbols
    assert "]" not in symbols


def test_kana_outside_openjtalk_table(get_analyzer: Callable[[str], Analyzer]) -> None:
    from pymecari.phonemes import to_phonemes, to_prosody_symbols

    result = get_analyzer("prons_pitch").analyze("ヷヸヹヺヵ")
    # Mecari keeps ヷ-ヺ in the pron (no hiragana for them) and reads ヵ as か.
    assert result.pron.startswith("ヷヸヹヺ")
    assert to_phonemes(result) == sp("v a v i v e v o k a")
    symbols = to_prosody_symbols(result)
    marks = {"^", "$", "[", "]", "#", "_"}
    assert [s for s in symbols if s not in marks] == sp("v a v i v e v o k a")


def test_tokyo_example_unchanged(get_analyzer: Callable[[str], Analyzer]) -> None:
    from pymecari.phonemes import to_prosody_symbols

    result = get_analyzer("prons_pitch").analyze("東京へ行きます")
    # models-20261217 predicts one phrase (models-20261212: two, "... e i [ k i m a ] ..."),
    # as shown in docs/PIPER_PLUS.md.
    assert to_prosody_symbols(result) == sp("^ t o [ o ky o o e i k i m a ] s u $")
