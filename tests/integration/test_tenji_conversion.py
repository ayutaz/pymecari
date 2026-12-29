"""Acceptance tests for the Google Tenji conversion surface.

The literal rule-conversion vectors are small selections from the Apache-2.0
licensed upstream Tenji tests (see ``tests/data/tenji_cases.json``).  Japanese
model-backed cases deliberately assert only the documented acceptance example
and otherwise use the installed model's result; this avoids treating guessed
Mecari readings as golden data.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pymecari.errors import ModelError, PymecariError
from pymecari.tenji import TenjiConverter, TenjiResult, kana_to_tenji, tenji_to_hiragana

CASES = json.loads(
    (Path(__file__).parents[1] / "data" / "tenji_cases.json").read_text(encoding="utf-8")
)


def _complete_spans(result: TenjiResult) -> None:
    """Check the complete byte edit stream and both coordinate systems."""

    source_bytes = result.input.encode("utf-8")
    destination_bytes = result.output.encode("utf-8")
    source_cursor = destination_cursor = 0
    for span in result.edits:
        assert span.source_byte_start == source_cursor
        assert span.destination_byte_start == destination_cursor
        assert span.source_byte_end >= span.source_byte_start
        assert span.destination_byte_end >= span.destination_byte_start
        source_slice = source_bytes[span.source_byte_start : span.source_byte_end]
        destination_slice = destination_bytes[
            span.destination_byte_start : span.destination_byte_end
        ]
        assert (
            source_slice.decode("utf-8")
            == result.input[span.source_codepoint_start : span.source_codepoint_end]
        )
        assert (
            destination_slice.decode("utf-8")
            == result.output[span.destination_codepoint_start : span.destination_codepoint_end]
        )
        assert span.source_codepoint_end - span.source_codepoint_start == span.source_length
        assert (
            span.destination_codepoint_end - span.destination_codepoint_start
            == span.destination_length
        )
        source_cursor = span.source_byte_end
        destination_cursor = span.destination_byte_end
    assert source_cursor == len(source_bytes)
    assert destination_cursor == len(destination_bytes)


def _case(section: str, case_id: str) -> dict[str, str]:
    return next(case for case in CASES[section] if case["id"] == case_id)


@pytest.mark.parametrize(
    "case",
    CASES["kana_to_tenji"],
    ids=[case["id"] for case in CASES["kana_to_tenji"]],
)
def test_official_kana_to_tenji_vectors(case: dict[str, str]) -> None:
    result = kana_to_tenji(case["input"])
    assert result.output == case["output"]
    assert result.stage == "kana_to_tenji"
    _complete_spans(result)


@pytest.mark.parametrize(
    "case",
    CASES["tenji_to_hiragana"],
    ids=[case["id"] for case in CASES["tenji_to_hiragana"]],
)
def test_official_tenji_to_hiragana_vectors(case: dict[str, str]) -> None:
    result = tenji_to_hiragana(case["input"])
    assert result.output == case["output"]
    assert result.stage == "tenji_to_hiragana"
    _complete_spans(result)


def test_unsupported_symbol_is_a_real_deletion_span() -> None:
    case = _case("kana_to_tenji", "unsupported_symbol_is_deleted")
    result = kana_to_tenji(case["input"])
    assert result.output == case["output"]
    deleted = [span for span in result.edits if span.destination_length == 0]
    assert deleted, "the unsupported code point must be represented by a deletion"
    assert any(
        result.input[span.source_codepoint_start : span.source_codepoint_end] == "💩"
        and span.changed
        for span in deleted
    )
    _complete_spans(result)


def _download_allowed() -> bool:
    return os.environ.get("PYMECARI_TEST_ALLOW_DOWNLOAD", "") == "1"


@pytest.fixture(scope="module")
def tenji_converter() -> Iterable[TenjiConverter]:
    try:
        converter = TenjiConverter(offline=not _download_allowed())
    except ModelError as exc:
        pytest.skip(f"Tenji models are unavailable: {exc}")
    try:
        yield converter
    finally:
        converter.close()


@pytest.mark.model("tenji", "tenji_whitespace")
@pytest.mark.parametrize(
    ("text", "decimal", "braille"),
    [("一・五", "1.5", "⠼⠁⠂⠑"), ("六十六・五", "66.5", "⠼⠋⠋⠂⠑")],
)
def test_kanji_decimal(
    tenji_converter: TenjiConverter, text: str, decimal: str, braille: str
) -> None:
    kana = tenji_converter.japanese_to_kana_for_tenji(text)
    result = tenji_converter.japanese_to_tenji(text)
    assert kana.output == decimal
    assert result.output == braille
    _complete_spans(kana)
    _complete_spans(result)


@pytest.mark.model("tenji", "tenji_whitespace")
def test_japanese_acceptance_example(tenji_converter: TenjiConverter) -> None:
    kana = tenji_converter.japanese_to_kana_for_tenji("東京の23区")
    assert kana.output == "とーきょーの 23く"
    _complete_spans(kana)

    braille = tenji_converter.japanese_to_tenji("東京の23区")
    assert braille.output == _case("kana_to_tenji", "braille_acceptance_kana")["output"]
    _complete_spans(braille)


@pytest.mark.model("tenji", "tenji_whitespace")
def test_japanese_acceptance_numbers_are_measured_from_the_model(
    tenji_converter: TenjiConverter,
) -> None:
    """Exercise the requested number/counter inputs without guessed readings."""

    for text in CASES["japanese_inputs"]:
        kana = tenji_converter.japanese_to_kana_for_tenji(text)
        braille = tenji_converter.japanese_to_tenji(text)
        assert kana.input == text
        assert isinstance(kana.output, str)
        assert isinstance(braille.output, str)
        _complete_spans(kana)
        _complete_spans(braille)
        # The model-backed converter must compose the same official rule
        # conversion as the model-free API for the measured kana output.
        assert braille.output == kana_to_tenji(kana.output).output


@pytest.mark.model("tenji", "tenji_whitespace")
def test_japanese_batch_and_iter_preserve_order(
    tenji_converter: TenjiConverter,
) -> None:
    inputs = ["東京", "平成", "3千3百円", "東京の23区"]
    expected = [tenji_converter.japanese_to_tenji(text).output for text in inputs]
    batch = tenji_converter.japanese_to_tenji_batch(inputs)
    streamed = list(tenji_converter.iter_japanese_to_tenji(iter(inputs)))
    assert [result.input for result in batch] == inputs
    assert [result.output for result in batch] == expected
    assert [result.output for result in streamed] == expected
    assert all(result.stage == "japanese_to_tenji" for result in batch + streamed)


@pytest.mark.model("tenji", "tenji_whitespace")
def test_japanese_converter_is_thread_safe_and_close_is_idempotent(
    tenji_converter: TenjiConverter,
) -> None:
    inputs = ["東京の23区", "平成", "3千3百円", "東京"] * 4
    with ThreadPoolExecutor(max_workers=8) as pool:
        outputs = list(pool.map(tenji_converter.japanese_to_tenji, inputs))
    assert [result.output for result in outputs] == [
        tenji_converter.japanese_to_tenji(text).output for text in inputs
    ]
    tenji_converter.close()
    tenji_converter.close()
    assert tenji_converter.closed
    with pytest.raises(PymecariError, match="closed"):
        tenji_converter.japanese_to_tenji("東京")
