"""Integration coverage for the explicit upstream analysis options."""

from __future__ import annotations

import pytest

from pymecari import _native
from pymecari.errors import AnalysisError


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


def test_ltsv_input_uses_upstream_parser_and_requires_one_block(get_analyzer) -> None:
    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    source = "surface:東京\teos:true\n"
    out = analyzer.analyze_options(source, input_format="ltsv", output_format="ltsv")
    assert isinstance(out, str)
    assert out.startswith("surface:東京\t")
    assert out.endswith("\n\n")
    with pytest.raises(ValueError, match="LTSV input requires"):
        analyzer.analyze_options(source, input_format="ltsv")
    with pytest.raises(AnalysisError, match="Invalid LTSV corpus input") as error:
        analyzer.analyze_options("token_type:private", input_format="ltsv", output_format="ltsv")
    assert "private" not in str(error.value).lower()
    with pytest.raises(AnalysisError, match="exactly one complete sentence"):
        analyzer.analyze_options(
            source + "surface:京都\teos:true\n",
            input_format="ltsv",
            output_format="mcorpus",
        )


@pytest.mark.parametrize("out_format", ["ltsv", "mcorpus"])
def test_cli_preserves_sentence_boundaries(get_analyzer, tmp_path, out_format):
    from pymecari import cli

    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    lines = [
        analyzer.analyze_options(t, output_format="mcorpus") for t in ("東京の23区", "京都へ行く")
    ]
    source = tmp_path / "in.mcorpus"
    output = tmp_path / "sentences"
    source.write_text("".join(lines), encoding="utf8")
    expected = "".join(
        analyzer.analyze_options(line.rstrip("\n"), input_format="corpus", output_format=out_format)
        for line in lines
    )
    assert (
        cli.main(
            [
                "corpus",
                str(source),
                "-o",
                str(output),
                "--model-path",
                str(analyzer.model_info.path),
                "--output-format",
                out_format,
                "--offline",
            ]
        )
        == 0
    )
    assert output.read_bytes() == expected.encode()
    if out_format == "ltsv":
        assert output.read_bytes().count(b"\n\n") == 2


def test_cli_accepts_ltsv_blocks(get_analyzer, tmp_path) -> None:
    from pymecari import cli

    _needs_options()
    analyzer = get_analyzer("prons_pitch")
    source = tmp_path / "in.ltsv"
    output = tmp_path / "out.ltsv"
    source.write_text(
        "surface:東京\teos:true\nsurface:京都\teos:true\n",
        encoding="utf8",
    )
    assert (
        cli.main(
            [
                "corpus",
                str(source),
                "-o",
                str(output),
                "--output-format",
                "ltsv",
                "--model-path",
                str(analyzer.model_info.path),
                "--offline",
            ]
        )
        == 0
    )
    assert output.read_bytes().count(b"\n\n") == 2
