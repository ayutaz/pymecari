"""Field selection must agree with model-backed full analysis at batch boundaries."""

from __future__ import annotations

import pytest

from pymecari import Analyzer

pytestmark = pytest.mark.native


@pytest.mark.parametrize(
    "model_name", ["readings", "readings_pitch", "prons", "prons_pitch", "tenji"]
)
def test_selected_fields_match_model_results(model_name: str) -> None:
    texts = ["東京の23区", "東京へ行く。", "平成", "東京へ行く。"]
    with Analyzer(model=model_name) as analyzer:
        if analyzer.model_info.has_pitch_accent:
            assert analyzer.analyze_fields(texts[0], "prosody")["prosody"]
        else:
            with pytest.raises(ValueError, match="prosody needs"):
                analyzer.analyze_batch_fields([], "prosody")
        results = [analyzer.analyze(text) for text in texts]
        expected = [result.to_dict() for result in results]
        assert analyzer.analyze_batch_fields(texts, "full", num_threads=2) == expected
        assert analyzer.analyze_batch_fields(texts, "pron", num_threads=2) == [
            {"pron": result.pron} for result in results
        ]
        fields = ("pron", "normalized", "tokens", "accent")
        rows = list(analyzer.analyze_iter_fields(iter(texts), fields, num_threads=2, batch_size=2))
        assert rows == [analyzer.analyze_fields(text, fields) for text in texts]
        for row, result in zip(rows, results, strict=True):
            assert row == {
                "pron": result.pron,
                "normalized_text": result.normalized_text,
                "tokens": [token.to_dict() for token in result.tokens],
                "accent_phrases": [
                    {"pron": a.pron, "mora_count": a.mora_count, "accent_type": a.accent_type}
                    for a in result.accent_phrases
                ],
            }
        assert [result.to_dict() for result in results] == expected
        for selection in (("accent",), ("tokens",), ("accent", "pron", "moras", "normalized")):
            projected = [
                {
                    key: value
                    for key, value in (
                        ("accent_phrases", row["accent_phrases"]),
                        ("pron", result.pron),
                        ("moras", list(result.moras)),
                        ("normalized_text", result.normalized_text),
                        ("tokens", row["tokens"]),
                    )
                    if {"accent_phrases": "accent", "normalized_text": "normalized"}.get(key, key)
                    in selection
                }
                for row, result in zip(rows, results, strict=True)
            ]
            assert analyzer.analyze_batch_fields(texts, selection, num_threads=2) == projected
            assert (
                list(analyzer.analyze_iter_fields(iter(texts), selection, batch_size=1))
                == projected
            )
            assert [analyzer.analyze_fields(t, selection) for t in texts] == projected
