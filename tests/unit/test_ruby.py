"""Pure Python tests for the restricted ruby and SSML adapters."""

from __future__ import annotations

import pytest

from pymecari import ModelInfo, PronPart, Token
from pymecari.ruby import parse_ruby, parse_ssml, to_reading_text, to_ruby
from pymecari.types import AnalysisResult


def _result() -> AnalysisResult:
    model = ModelInfo("readings", "models-test", None, None, "readings", False)
    parts = (PronPart("きょう", ("きょ", "う"), False, False, False, False, None),)
    token = Token("今日", "今日", "", 0, 2, 0, 6, 0, 2, 0, 6, False, None, parts)
    return AnalysisResult("今日!", "今日!", (token,), "", False, model)


def test_to_reading_text_and_ruby_escape() -> None:
    result = _result()
    assert to_reading_text(result) == "きょう!"
    assert to_ruby(result) == "<ruby><rb>今日</rb><rt>きょう</rt></ruby>!"


def test_ruby_round_trip_offsets_and_entities() -> None:
    parsed = parse_ruby("前 &lt;<ruby><rb>今日</rb><rt>きょう</rt></ruby>！")
    assert parsed.text == "前 <今日！"
    assert parsed.overrides[0].start == 3
    assert parsed.overrides[0].end == 5
    assert parsed.overrides[0].pron == "きょう"


def test_ruby_shorthand_and_rp() -> None:
    parsed = parse_ruby("<ruby>東京<rp>(</rp><rt>とうきょう</rt><rp>)</rp></ruby>")
    assert parsed.text == "東京"
    assert parsed.overrides[0].pron == "とうきょう"


@pytest.mark.parametrize(
    "markup", ["<ruby>東京</ruby>", "<b>東京</b>", "<ruby><rt>とうきょう</rt>東京</ruby>"]
)
def test_ruby_rejects_ambiguous_or_unsupported_markup(markup: str) -> None:
    with pytest.raises(ValueError, match=r"ruby|unsupported"):
        parse_ruby(markup)


def test_ssml_sub_and_phoneme() -> None:
    parsed = parse_ssml(
        '<speak>今日は<sub alias="とうきょう">東京</sub>。'
        '<phoneme alphabet="x-mecari" ph="はし">箸</phoneme></speak>'
    )
    assert parsed.text == "今日は東京。箸"
    assert [(o.start, o.end, o.pron) for o in parsed.overrides] == [
        (3, 5, "とうきょう"),
        (6, 7, "はし"),
    ]


@pytest.mark.parametrize(
    "markup",
    [
        "<speak><break time='1s'/></speak>",
        '<phoneme alphabet="ipa" ph="k">今日</phoneme>',
        "<speak><sub>東京</sub></speak>",
    ],
)
def test_ssml_rejects_timing_or_unknown_pronunciation(markup: str) -> None:
    with pytest.raises(ValueError, match=r"SSML|unsupported"):
        parse_ssml(markup)
