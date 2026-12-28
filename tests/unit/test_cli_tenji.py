"""CLI tests for the Tenji conversion subcommand."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pymecari import cli
from pymecari.tenji import EditSpan, TenjiResult


def _result(source: str, output: str, stage: str) -> TenjiResult:
    return TenjiResult(
        source,
        output,
        stage,  # type: ignore[arg-type]
        (
            EditSpan(
                0,
                len(source.encode()),
                0,
                len(output.encode()),
                0,
                len(source),
                0,
                len(output),
                source != output,
            ),
        ),
    )


def test_kana_to_tenji_outputs_json_edits(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "kana_to_tenji", lambda text: _result(text, "⠞", "kana_to_tenji"))
    assert cli.main(["tenji", "kana-to-tenji", "と"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["input"] == "と"
    assert row["output"] == "⠞"
    assert row["edits"][0]["source_byte_end"] == 3
    assert row["edits"][0]["destination_codepoint_end"] == 1


def test_tenji_reads_stdin_lines(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cli, "tenji_to_hiragana", lambda text: _result(text, "と", "tenji_to_hiragana")
    )
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("⠞\n"))
    assert cli.main(["tenji", "tenji-to-hiragana"]) == 0
    assert json.loads(capsys.readouterr().out)["output"] == "と"


def test_japanese_operation_passes_model_options(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    class FakeConverter:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

        def japanese_to_tenji(self, text: str) -> TenjiResult:
            return _result(text, "⠞", "japanese_to_tenji")

        def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(cli, "TenjiConverter", FakeConverter)
    assert (
        cli.main(
            [
                "tenji",
                "japanese-to-tenji",
                "東京",
                "--offline",
                "--use-pron-aligner",
                "--max-decompressed-bytes",
                "2MiB",
            ]
        )
        == 0
    )
    assert seen["offline"] is True
    assert seen["use_pron_aligner"] is True
    assert seen["max_decompressed_bytes"] == 2 * 1024 * 1024
    assert seen["closed"] is True
    assert json.loads(capsys.readouterr().out)["stage"] == "japanese_to_tenji"


def test_tenji_max_text_chars_rejects_before_conversion(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called = False

    def convert(_: str) -> TenjiResult:
        nonlocal called
        called = True
        return _result("長い", "⠞", "kana_to_tenji")

    monkeypatch.setattr(cli, "kana_to_tenji", convert)
    assert cli.main(["tenji", "kana-to-tenji", "長い", "--max-text-chars", "1"]) == 1
    assert not called
    assert "max-text-chars" in capsys.readouterr().err


def test_preprocess_tenji_fields_uses_only_requested_conversion(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.txt"
    output = tmp_path / "output.jsonl"
    source.write_text("東京\n", encoding="utf-8")
    seen: dict[str, Any] = {}

    class FakeConverter:
        def __init__(self, **_: Any) -> None:
            pass

        def japanese_to_kana_for_tenji(self, text: str) -> TenjiResult:
            seen["kana"] = seen.get("kana", 0) + 1
            return _result(text, "とうきょう", "japanese_to_kana")

        def japanese_to_tenji(self, text: str) -> TenjiResult:
            seen["braille"] = seen.get("braille", 0) + 1
            return _result(text, "⠞", "japanese_to_tenji")

        def close(self) -> None:
            pass

    class FakeAnalyzer:
        def __init__(self, *, fields: Any, **kwargs: Any) -> None:
            self._want_kana = "tenji_kana" in fields
            self._want_braille = "tenji" in fields
            self._converter = FakeConverter()
            self.model_info = type("Info", (), {"has_pitch_accent": False})()

        def analyze_iter(self, texts: Any, **kwargs: Any) -> Any:
            for text in texts:
                yield type(
                    "Result",
                    (),
                    {
                        "source": text,
                        "kana": self._converter.japanese_to_kana_for_tenji(text)
                        if self._want_kana
                        else None,
                        "braille": self._converter.japanese_to_tenji(text)
                        if self._want_braille
                        else None,
                    },
                )()

        def close(self) -> None:
            self._converter.close()

    monkeypatch.setattr(cli, "TenjiPreprocessAnalyzer", FakeAnalyzer)
    assert (
        cli.main(
            [
                "preprocess",
                str(source),
                "-o",
                str(output),
                "--model",
                "tenji",
                "--fields",
                "tenji_kana",
            ]
        )
        == 0
    )
    row = json.loads(output.read_text(encoding="utf-8"))
    assert row["tenji_kana"] == "とうきょう"
    assert "braille" not in seen


def test_preprocess_model_free_hiragana_resumes_without_model(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.txt"
    output = tmp_path / "output.jsonl"
    cache = tmp_path / "cache.sqlite"
    source.write_text("⠞\n⠞⠒\n", encoding="utf-8")

    class FakeAnalyzer:
        def __init__(self, *, fields: Any, **_: Any) -> None:
            assert fields == ["tenji_hiragana", "tenji_hiragana_edits"]
            self.model_info = type("Info", (), {"has_pitch_accent": False})()

        def analyze_iter(self, texts: Any, **_: Any) -> Any:
            for text in texts:
                yield type(
                    "Result",
                    (),
                    {
                        "source": text,
                        "kana": None,
                        "braille": None,
                        "hiragana": _result(text, "と", "tenji_to_hiragana"),
                    },
                )()

        def close(self) -> None:
            return None

    monkeypatch.setattr(cli, "TenjiPreprocessAnalyzer", FakeAnalyzer)
    args = [
        "preprocess",
        str(source),
        "-o",
        str(output),
        "--fields",
        "tenji_hiragana,tenji_hiragana_edits",
        "--cache",
        str(cache),
        "--checkpoint-every",
        "1",
        "--keep-checkpoint",
    ]
    assert cli.main(args) == 0
    assert cli.main([*args, "--resume"]) == 0
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert [row["tenji_hiragana"] for row in rows] == ["と", "と"]
