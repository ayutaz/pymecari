"""Tests for the optional g2pflow adapter without installing g2pflow."""

import sys
import types
from dataclasses import dataclass

import pytest

from pymecari.candidates import AnalysisCandidate
from pymecari.compat.g2pflow import (
    convert_analysis_candidates,
    convert_readings_nbest,
    convert_spans_nbest,
)


@dataclass(frozen=True)
class Model:
    pron_type: str = "prons"


@dataclass(frozen=True)
class Token:
    surface: str
    pron: str
    start: int
    end: int


@dataclass(frozen=True)
class Result:
    text: str
    tokens: tuple[Token, ...]
    model: Model = Model()


def install_fake_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    @dataclass(frozen=True)
    class KanaSegment:
        start: int
        end: int
        surface: str
        pron: str = ""
        kana: str = ""

    @dataclass(frozen=True)
    class KanaReading:
        kana: str
        pronunciation: str | None = None

    backend = types.ModuleType("g2pflow.converters.japanese")
    backend.KanaSegment = KanaSegment
    backend.KanaReading = KanaReading
    converters = types.ModuleType("g2pflow.converters")
    converters.japanese = backend
    root = types.ModuleType("g2pflow")
    root.converters = converters
    monkeypatch.setitem(sys.modules, "g2pflow", root)
    monkeypatch.setitem(sys.modules, "g2pflow.converters", converters)
    monkeypatch.setitem(sys.modules, "g2pflow.converters.japanese", backend)


class FakeConverter:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, int | None]] = []

    def convert_readings(self, segments, candidates, *, max_readings=None):
        self.calls.append((segments, candidates, max_readings))
        # A minimal g2pflow-shaped object. The adapter only requires text and
        # non-empty readings for its boundary checks.
        return [
            types.SimpleNamespace(text=segment.surface, readings=[values])
            for segment, values in zip(segments, candidates, strict=True)
        ]


def test_convert_readings_nbest_preserves_candidate_order(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_backend(monkeypatch)
    result = Result("猫", (Token("猫", "ねこ", 0, 1),))
    converter = FakeConverter()

    words = convert_readings_nbest(
        result,
        converter,
        candidate_readings=[["ねこ", "ネコ", types.SimpleNamespace(pron="にゃんこ")]],
        max_readings=3,
    )

    assert [r.pronunciation for r in converter.calls[0][1][0]] == ["ネコ", "ネコ", "ニャンコ"]
    assert converter.calls[0][2] == 3
    assert words[0].text == "猫"


def test_convert_readings_nbest_keeps_top1_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_backend(monkeypatch)
    result = Result("猫", (Token("猫", "ねこ", 0, 1),))
    converter = FakeConverter()
    convert_readings_nbest(result, converter)
    assert [r.pronunciation for r in converter.calls[0][1][0]] == ["ネコ"]
    assert converter.calls[0][2] == 1


def test_convert_spans_nbest_indexes_candidates_by_token(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_backend(monkeypatch)
    result = Result(
        "猫、犬",
        (
            Token("猫", "ねこ", 0, 1),
            Token("犬", "いぬ", 2, 3),
        ),
    )
    converter = FakeConverter()
    spans = convert_spans_nbest(
        result,
        converter,
        candidate_readings=[["ねこ", "ネコ"], ["いぬ", "イヌ"]],
        max_readings=2,
    )
    assert [s.text for s in spans] == ["猫", "、", "犬"]
    assert [[r.pronunciation for r in call[1][0]] for call in converter.calls] == [
        ["ネコ", "ネコ"],
        ["イヌ", "イヌ"],
    ]


def test_convert_analysis_candidates_keeps_native_paths_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_backend(monkeypatch)
    result = Result("猫犬", (Token("猫", "ねこ", 0, 1), Token("犬", "いぬ", 1, 2)))
    converter = FakeConverter()
    candidates = (
        AnalysisCandidate(
            rank=1,
            pron="ねこいぬ",
            score=-1.0,
            tokens=(
                {"start": 0, "end": 1, "surface": "猫", "pron": "ねこ"},
                {"start": 1, "end": 2, "surface": "犬", "pron": "いぬ"},
            ),
        ),
        AnalysisCandidate(
            rank=2,
            pron="にゃんこいぬ",
            score=-2.0,
            tokens=(
                {"start": 0, "end": 1, "surface": "猫", "pron": "にゃんこ"},
                {"start": 1, "end": 2, "surface": "犬", "pron": "いぬ"},
            ),
        ),
    )
    converted = convert_analysis_candidates(result, converter, candidates)
    assert [(item.rank, item.score) for item in converted] == [(1, -1.0), (2, -2.0)]
    assert len(converter.calls) == 2
    assert [[r.pronunciation for r in call[1][0]] for call in converter.calls] == [
        ["ネコ"],
        ["ニャンコ"],
    ]
    # Each path has one candidate per token. No cross-product is passed to
    # g2pflow, so a synthetic (猫=ねこ, 犬=...) path cannot be created here.
    assert all(
        len(call[1]) == 2 and all(len(row) == 1 for row in call[1]) for call in converter.calls
    )


def test_convert_analysis_candidates_rejects_missing_token_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_backend(monkeypatch)
    result = Result("猫", (Token("猫", "ねこ", 0, 1),))
    candidate = AnalysisCandidate(rank=1, pron="ねこ", tokens=())
    with pytest.raises(ValueError, match="one token payload"):
        convert_analysis_candidates(result, FakeConverter(), (candidate,))


@pytest.mark.parametrize("value", [0, -1, True, "2"])
def test_convert_readings_nbest_rejects_invalid_limit(
    monkeypatch: pytest.MonkeyPatch, value: object
) -> None:
    install_fake_backend(monkeypatch)
    result = Result("猫", (Token("猫", "ねこ", 0, 1),))
    with pytest.raises(ValueError, match="max_readings"):
        convert_readings_nbest(result, FakeConverter(), max_readings=value)  # type: ignore[arg-type]
