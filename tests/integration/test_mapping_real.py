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
