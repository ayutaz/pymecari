"""Model metadata and per-model output shape (all four official models)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult, ModelInfo

EXPECTED = {
    "readings": ("readings", False),
    "readings_pitch": ("readings", True),
    "prons": ("prons", False),
    "prons_pitch": ("prons", True),
}

SENTENCES = (
    "今日はいい天気です。",
    "東京都に住んでいます",
    "日本語の文章を解析します。",
)

HIRAGANA = re.compile(r"[\u3041-\u3096]")
KATAKANA = re.compile(r"[\u30a1-\u30fa]")  # letters only, not "ー"


def _model_info(analyzer: Analyzer) -> ModelInfo:
    info = analyzer.model_info
    return info() if callable(info) else info


def test_model_info(model_name: str, analyzer: Analyzer) -> None:
    from pymecari.types import ModelInfo

    info = _model_info(analyzer)
    assert isinstance(info, ModelInfo)
    pron_type, has_pitch = EXPECTED[model_name]
    assert info.name == model_name
    assert info.pron_type == pron_type
    assert info.has_pitch_accent is has_pitch
    assert isinstance(info.release, str)
    assert info.release


@pytest.mark.parametrize("text", SENTENCES)
def test_result_matches_model_info(
    model_name: str,
    analyzer: Analyzer,
    text: str,
    invariants: Callable[[AnalysisResult, str], None],
) -> None:
    info = _model_info(analyzer)
    result = analyzer.analyze(text)
    invariants(result, text)
    assert result.has_pitch_accent is info.has_pitch_accent
    assert result.model == info
    assert result.tokens, "a Japanese sentence yields tokens"
    parts = [p for t in result.tokens for p in t.pron_parts]
    assert parts
    if info.has_pitch_accent:
        assert result.accent_phrases, "pitch models produce accent phrases"
        assert any(p.has_accent for p in parts)
        assert any(p.phrase_start for p in parts)
    else:
        assert result.accent_phrases == ()
        assert all(p.accent_type is None for p in parts)
        assert all(not p.has_accent for p in parts)


def test_pron_script_by_model(model_name: str, analyzer: Analyzer) -> None:
    """Every model answers in hiragana; prons models use the long-vowel mark."""
    result = analyzer.analyze("今日はいい天気です")
    assert not KATAKANA.search(result.pron), result.pron
    assert HIRAGANA.search(result.pron), result.pron
    if EXPECTED[model_name][0] == "readings":
        assert "きょう" in result.pron
    else:
        assert "きょー" in result.pron


def test_token_pron_concatenates_to_result_pron(model_name: str, analyzer: Analyzer) -> None:
    result = analyzer.analyze("今日はいい天気です。明日は雨でしょう。")
    assert result.pron == "".join(t.pron for t in result.tokens)


def test_accent_phrase_shape(get_analyzer: Callable[[str], Analyzer]) -> None:
    result = get_analyzer("prons_pitch").analyze("今日はいい天気です")
    phrases = result.accent_phrases
    assert phrases
    assert "".join(ap.pron for ap in phrases) == result.pron
    for ap in phrases:
        assert "".join(ap.moras) == ap.pron
        assert ap.accent_type is None or 0 <= ap.accent_type <= len(ap.moras)
