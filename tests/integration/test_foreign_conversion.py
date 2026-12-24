"""Installed native smoke tests for the standalone foreign model.

The fixture is intentionally model-backed: when the native library or the
official auxiliary model is unavailable, the repository conftest skips these
tests with an explicit reason. No fallback transliteration is accepted.
"""

from __future__ import annotations

import pytest

from pymecari import ForeignToKanaConverter, models

pytestmark = [pytest.mark.native, pytest.mark.model("foreign_to_kana")]


def test_foreign_conversion_preserves_surfaces_and_order() -> None:
    with ForeignToKanaConverter(offline=True) as converter:
        result = converter.convert("emperor world")
    assert [surface for surface, _ in result] == ["emperor", "world"]
    assert all(pron is None or isinstance(pron, str) for _, pron in result)


def test_foreign_batch_and_iterator_match_single_calls() -> None:
    with ForeignToKanaConverter(offline=True) as converter:
        texts = ["emperor", "world unknown_token_123"]
        assert converter.convert_batch(texts) == [converter.convert(text) for text in texts]
        assert list(converter.iter_convert(texts)) == [converter.convert(text) for text in texts]


def test_foreign_model_is_explicitly_cached() -> None:
    assert models.is_cached("foreign_to_kana")
