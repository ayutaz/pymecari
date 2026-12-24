"""Integration coverage for the explicit upstream analysis options."""

from __future__ import annotations

import pytest

from pymecari import _native


def _needs_options() -> None:
    if not _native.has_analyze_ex_api():
        pytest.skip("native library without mecari_engine_analyze_ex (ABI minor < 6)")


def test_plain_options_formats(get_analyzer) -> None:  # type: ignore[no-untyped-def]
    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    text = "東京の23区"
    result = analyzer.analyze_options(text, output_format="compact")
    assert result.text == text
    assert result.pron
    assert analyzer.analyze_options(text, output_format="pron") == result.pron
    mcorpus = analyzer.analyze_options(text, output_format="mcorpus")
    ltsv = analyzer.analyze_options(text, output_format="ltsv")
    assert isinstance(mcorpus, str)
    assert mcorpus.endswith("\n")
    assert isinstance(ltsv, str)
    assert "surface:" in ltsv


def test_plain_options_can_disable_normalization_and_pitch(get_analyzer) -> None:  # type: ignore[no-untyped-def]
    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    out = analyzer.analyze_options(
        "東京の23区",
        output_format="mcorpus",
        normalize_input=False,
        predict_accents=False,
    )
    assert isinstance(out, str)
    assert out.startswith("東京")


def test_corpus_markup_constraints(get_analyzer) -> None:  # type: ignore[no-untyped-def]
    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    out = analyzer.analyze_options(
        "東京{とうきょう}の{の}23区{にじゅうさんく}",
        input_format="corpus",
        output_format="mcorpus",
        apply_markup_constraints=True,
    )
    assert isinstance(out, str)
    assert "東京" in out
    assert "とーきょー" in out
