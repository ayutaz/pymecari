"""Coordinate invariants for mappings produced by the real RC1 native engine."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from pymecari import Analyzer, map_analysis
from pymecari.mapping import TextSpan

pytestmark = [pytest.mark.native, pytest.mark.model("prons")]


def _assert_span(span: TextSpan, source: str) -> None:
    start = span.start
    end = span.end
    byte_start = span.byte_start
    byte_end = span.byte_end
    assert 0 <= start <= end <= len(source)
    assert span.text == source[start:end]
    assert byte_start == len(source[:start].encode("utf-8"))
    assert byte_end == len(source[:end].encode("utf-8"))


@pytest.mark.parametrize(
    "text",
    [
        "東京の23区",
        " ㈱ＡＢＣ😀 ",
        "NFKC: １２３",
        "絵文字😀と結合e\u0301",
        "東京\n\nの",
        "A\u0301　😀",
    ],
)
def test_real_mapping_preserves_original_and_normalized_coordinates(
    get_analyzer: Callable[[str], Analyzer], text: str
) -> None:
    """Real token spans remain valid for normalization, emoji, and ignored gaps."""
    result = get_analyzer("prons").analyze(text)
    mapped = map_analysis(result)

    assert mapped.original_text == result.text == text
    assert mapped.normalized_text == result.normalized_text
    for token in mapped.tokens:
        _assert_span(token.original, result.text)
        _assert_span(token.normalized, result.normalized_text)
        for mora in token.moras:
            _assert_span(mora.original, result.text)
            _assert_span(mora.normalized, result.normalized_text)
            assert mora.granularity == "token"
            assert not mora.exact
            for phoneme in mora.phonemes:
                _assert_span(phoneme.original, result.text)
                _assert_span(phoneme.normalized, result.normalized_text)
                assert phoneme.granularity == "token"
                assert not phoneme.exact
    for gap in mapped.gaps:
        if gap.original is not None:
            _assert_span(gap.original, result.text)
        if gap.normalized is not None:
            _assert_span(gap.normalized, result.normalized_text)


def test_real_normalization_keeps_coordinate_spaces_separate(
    get_analyzer: Callable[[str], Analyzer],
) -> None:
    """NFKC changes do not make normalized offsets valid in the original text."""
    text = "㈱ＡＢＣ １２３"
    result = get_analyzer("prons").analyze(text)
    mapped = map_analysis(result)

    assert result.normalized_text != result.text
    assert any(token.original.text != token.normalized.text for token in mapped.tokens)
    for token in mapped.tokens:
        assert token.original.text == result.text[token.original.start : token.original.end]
        assert (
            token.normalized.text
            == result.normalized_text[token.normalized.start : token.normalized.end]
        )


@pytest.mark.model("prons_pitch")
@pytest.mark.parametrize(
    "text", ["今日は晴れ。", " ㈱ＡＢＣ 3.5ドル", "か\u3099くせい 😀", "東京、京都。", "  "]
)
def test_phrase_mapping_preserves_original_offsets_and_output_ranges(
    get_analyzer: Callable[[str], Analyzer], text: str
) -> None:
    r = get_analyzer("prons_pitch").analyze(text)
    mapped = map_analysis(r, include_accent=True)
    assert mapped.accent_phrases is not None
    previous_mora = previous_phone = 0
    for ref, phrase in zip(r.accent_phrases, mapped.accent_phrases, strict=True):
        _assert_span(phrase.original, text)
        _assert_span(phrase.normalized, r.normalized_text)
        assert phrase.original.text == ref.text
        assert phrase.accent_type == ref.accent_type
        assert phrase.mora_start == previous_mora
        assert phrase.phoneme_start == previous_phone
        units = mapped.moras[phrase.mora_start : phrase.mora_end]
        assert (
            tuple(p for m in units for p in m.phonemes)
            == mapped.phonemes[phrase.phoneme_start : phrase.phoneme_end]
        )
        if phrase.nucleus_mora_index is not None:
            assert ref.accent_type
            assert mapped.moras[phrase.nucleus_mora_index].value == ref.moras[ref.accent_type - 1]
        previous_mora, previous_phone = phrase.mora_end, phrase.phoneme_end
    assert previous_mora == len(mapped.moras)
    assert previous_phone == len(mapped.phonemes)
