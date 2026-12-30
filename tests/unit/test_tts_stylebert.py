from __future__ import annotations

from types import SimpleNamespace

import pytest

from pymecari.tts import style_bert_vits2_features
from pymecari.types import AnalysisResult, ModelInfo, PronPart, Token


def _result(*, has_accent: bool = True, text: str = "か") -> AnalysisResult:
    part = PronPart(text, tuple(text), False, False, has_accent, True, 0 if has_accent else None)
    token = Token(
        text,
        text,
        "",
        0,
        len(text),
        0,
        len(text.encode()),
        0,
        len(text),
        0,
        len(text.encode()),
        False,
        None,
        (part,),
    )
    model = ModelInfo("test", "test", None, None, "prons", True)
    return AnalysisResult(text, text, (token,), "", True, model)


def test_style_bert_requires_explicit_spans() -> None:
    with pytest.raises(ValueError, match="bert_spans"):
        style_bert_vits2_features(SimpleNamespace(), [])


def test_style_bert_rejects_split_mecari_token() -> None:
    with pytest.raises(ValueError, match="splits"):
        style_bert_vits2_features(_result(text="かき"), [(0, 1), (1, 2)])


def test_style_bert_rejects_unknown_pitch() -> None:
    with pytest.raises(ValueError, match="known pitch"):
        style_bert_vits2_features(_result(has_accent=False), [(0, 1)])
