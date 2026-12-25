from __future__ import annotations

import argparse
import io
from pathlib import Path

import pytest

from pymecari import cli


def test_corpus_input_detection_and_blocks(tmp_path: Path) -> None:
    assert cli._corpus_input_format(tmp_path / "x.mcorpus", "detect") == "corpus"
    assert cli._corpus_input_format(tmp_path / "x.ltsv", "detect") == "ltsv"
    assert cli._corpus_input_format(tmp_path / "x.txt", "detect") == "plain"
    assert list(cli._iter_corpus_units(io.StringIO("a\nb\n\nc\n"), 2)) == [
        (1, "a"),
        (2, "b"),
        (4, "c"),
    ]


def test_ltsv_units_end_at_blank_or_eos() -> None:
    stream = io.StringIO(
        "surface:東京\teos:false\nsurface:です\teos:true\nsurface:京都\teos:true\nsurface:長い\n\n"
    )
    assert list(cli._iter_ltsv_units(stream, 40)) == [
        (1, "surface:東京\teos:false\nsurface:です\teos:true"),
        (3, "surface:京都\teos:true"),
        (4, "surface:長い"),
    ]
    assert list(cli._iter_corpus_units(io.StringIO("long" * 30000 + "\nok\n"), 2)) == [
        (1, None),
        (2, "ok"),
    ]


def test_corpus_detects_ltsv_and_does_not_overwrite_input(tmp_path: Path) -> None:
    source = tmp_path / "x.ltsv"
    source.write_bytes(b"surface:test\n\n")
    assert cli._corpus_input_format(source, "detect") == "ltsv"
    assert cli._corpus_input_format(source, "corpus") == "ltsv"
    out = tmp_path / "out"
    assert cli.main(["corpus", str(source), "--output-format", "json", "-o", str(out)]) == 2
    assert not out.exists()
    assert cli.main(["corpus", str(source), "--input-format", "plain", "-o", str(source)]) == 2
    assert source.read_bytes() == b"surface:test\n\n"


def test_corpus_command_plain_json(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "input.txt"
    output = tmp_path / "output.jsonl"
    source.write_text("東京\n京都\n", encoding="utf-8")

    class Result:
        def __init__(self, text: str) -> None:
            self.text = text

        def to_dict(self) -> dict[str, str]:
            return {"text": self.text}

    class FakeAnalyzer:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            pass

        def analyze_options(self, text: str, **kwargs):
            assert kwargs["input_format"] == "plain"
            assert kwargs["normalize_input"] is False
            return Result(text)

    monkeypatch.setattr(cli, "Analyzer", FakeAnalyzer)
    args = argparse.Namespace(
        input=str(source),
        output=str(output),
        input_format="plain",
        output_format="json",
        model="prons_pitch",
        model_path=None,
        offline=True,
        normalize_input=False,
        predict_accents=True,
        apply_markup_constraints=False,
        ignore_markup_pitch_accent=False,
        on_error="fail",
        max_text_chars=None,
    )
    assert cli._cmd_corpus(args) == 0
    assert output.read_text(encoding="utf-8").splitlines() == [
        '{"text": "東京"}',
        '{"text": "京都"}',
    ]

    incomplete = tmp_path / "partial.jsonl"
    args.output = str(incomplete)
    args.max_text_chars = 2
    source.write_text("東京\n東京都\n", encoding="utf-8")
    assert cli._cmd_corpus(args) == 2
    assert not incomplete.exists()
    args.max_text_chars = None
    assert cli._cmd_corpus(args) == 0
    assert incomplete.exists()


def test_corpus_concurrent_writer_is_not_replaced(tmp_path: Path) -> None:
    dest = tmp_path / "winner"

    def publish() -> None:
        with cli._corpus_output(dest) as output:
            output.write("late")
            dest.write_bytes(b"winner")

    with pytest.raises(FileExistsError):
        publish()
    assert dest.read_bytes() == b"winner"
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.parametrize("flag", ["TRUE", "Yes", "y", "t", "1"])
def test_ltsv_bounds_whole_sentence_and_recovers_at_eos(flag: str) -> None:
    good = f"surface:b\teos:{flag}"
    long = "surface:" + "a" * 12 + "\teos:true\tother:" + "b" * 100000
    stream = io.StringIO(f"\nsurface:abc\nsurface:abc\n{good}\n{long}\n{good}\n{good}")
    assert list(cli._iter_ltsv_units(stream, 22)) == [(2, None), (5, None), (6, good), (7, good)]


def test_old_native_rejects_ltsv_before_entering_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    from pymecari import _native

    monkeypatch.setattr(_native, "abi_minor_version", lambda: 8)
    engine = object.__new__(_native.NativeEngine)
    with pytest.raises(_native.NativeLibraryError, match="minor >= 9"):
        engine.analyze_ex("surface:x", _native.INPUT_LTSV, _native.OUTPUT_LTSV, 0)
