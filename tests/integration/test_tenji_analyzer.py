"""Focused integration coverage for Mecari's fifth (Tenji) model."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

from pymecari.errors import PymecariError

if TYPE_CHECKING:
    from pymecari import Analyzer


TEXTS = ["東京の23区", "平成五年", "3000本", "Pythonと日本語"]


@pytest.mark.model("tenji")
def test_tenji_analyzer_structured_result_has_no_pitch(
    get_analyzer: Callable[[str], Analyzer],
) -> None:
    analyzer = get_analyzer("tenji")
    result = analyzer.analyze(TEXTS[0])
    assert result.text == TEXTS[0]
    assert result.has_pitch_accent is False
    assert result.model.name == "tenji"
    assert result.accent_phrases == ()
    assert result.pron
    assert all(part.accent_type is None for token in result.tokens for part in token.pron_parts)


@pytest.mark.model("tenji")
@pytest.mark.parametrize("threads", [1, 4])
def test_tenji_batch_and_iter_keep_order(
    get_analyzer: Callable[[str], Analyzer], threads: int
) -> None:
    analyzer = get_analyzer("tenji")
    batch = analyzer.analyze_batch(TEXTS, num_threads=threads)
    streamed = list(analyzer.analyze_iter(TEXTS, num_threads=threads, batch_size=2))
    assert [item.text for item in batch] == TEXTS
    assert [item.text for item in streamed] == TEXTS
    assert [item.pron for item in batch] == [item.pron for item in streamed]


@pytest.mark.model("tenji")
def test_tenji_invalid_input_and_close_are_reported() -> None:
    from pymecari import Analyzer

    analyzer = Analyzer("tenji", offline=True)
    with pytest.raises(TypeError):
        analyzer.analyze(1)  # type: ignore[arg-type]
    analyzer.close()
    with pytest.raises(PymecariError):
        analyzer.analyze("東京")
