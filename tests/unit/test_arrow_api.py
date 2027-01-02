"""Bounded Arrow RecordBatch API tests."""

from __future__ import annotations

import pytest


class _Phrase:
    def to_dict(self):
        return {"pron": "とーきょー", "accent_type": 0, "mora_count": 4}


class _Token:
    def to_dict(self):
        return {"surface": "東京", "pron": "とーきょー"}


class _Result:
    pron = "とーきょー"
    normalized_text = "東京"
    accent_phrases = (_Phrase(),)
    tokens = (_Token(),)


class _Analyzer:
    def __init__(self):
        self.seen = []

    def analyze_batch(self, texts, *, num_threads=None):
        self.seen = list(texts)
        return [_Result() for _ in self.seen]


def test_add_analysis_columns_preserves_nulls_and_order() -> None:
    pa = pytest.importorskip("pyarrow")
    from pymecari.arrow import add_analysis_columns

    batch = pa.record_batch({"id": [1, 2, 3], "text": ["東京", None, "大阪"]})
    analyzer = _Analyzer()
    result = add_analysis_columns(
        batch,
        analyzer,
        fields=("pron", "normalized_text", "accent_phrases", "tokens"),
        num_threads=2,
    )
    assert analyzer.seen == ["東京", "大阪"]
    assert result.column("pron").to_pylist() == ["とーきょー", None, "とーきょー"]
    assert result.column("normalized_text").to_pylist() == ["東京", None, "東京"]
    assert result.column("accent_phrases")[0].as_py()[0]["accent_type"] == 0
    assert result.column("tokens")[1].as_py() is None


def test_add_analysis_columns_rejects_duplicate_and_bad_fields() -> None:
    pa = pytest.importorskip("pyarrow")
    from pymecari.arrow import add_analysis_columns

    batch = pa.record_batch({"text": ["東京"], "pron": ["old"]})
    with pytest.raises(ValueError, match="already exist"):
        add_analysis_columns(batch, _Analyzer())
    with pytest.raises(ValueError, match="unknown"):
        add_analysis_columns(pa.record_batch({"text": ["東京"]}), _Analyzer(), fields=("bad",))


def test_add_analysis_columns_rejects_non_record_batch() -> None:
    from pymecari.arrow import add_analysis_columns

    with pytest.raises(TypeError, match="RecordBatch"):
        add_analysis_columns([], _Analyzer())
