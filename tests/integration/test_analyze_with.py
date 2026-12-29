"""Forced readings (Analyzer.analyze_with), user dictionaries and markup analysis
with the real native library and models."""

from __future__ import annotations

import contextlib
import os
import random
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult

    Invariants = Callable[[AnalysisResult, str], None]

PITCH_MODELS = ("readings_pitch", "prons_pitch")


@pytest.fixture(autouse=True)
def _needs_markup_api() -> None:
    from pymecari import _native

    if not _native.has_markup_api():
        pytest.skip("native library without the markup API (C ABI v1 minor >= 3)")


def _sentences() -> list[str]:
    import golden_outputs  # tests/integration, shipped with the install test

    return [text for _sid, text in golden_outputs.load_sentences()]


def test_no_override_is_analyze(analyzer: Analyzer) -> None:
    for text in ("今日は良い天気です。", "", "  "):
        assert analyzer.analyze_with(text).to_dict() == analyzer.analyze(text).to_dict()


def test_forced_reading(analyzer: Analyzer, invariants: Invariants) -> None:
    from pymecari import ReadingOverride

    text = "今日は良い天気です。"
    r = analyzer.analyze_with(text, [ReadingOverride(0, 2, "こんにち")])
    invariants(r, text)
    assert r.pron.startswith("こんにち")
    base = analyzer.analyze(text)
    # Every other token keeps its pronunciation.
    assert r.pron[len("こんにち") :] == base.pron[len(base.tokens[0].pron) :]
    assert r.tokens[0].surface == "今日"


def test_override_inside_a_token(
    get_analyzer: Callable[[str], Analyzer], invariants: Invariants
) -> None:
    from pymecari import ReadingOverride

    a = get_analyzer("prons")
    text = "東京都庁は新宿にあります。"
    r = a.analyze_with(text, [ReadingOverride(1, 3, "きょーと")])
    invariants(r, text)
    assert "きょーと" in r.pron
    assert any(t.surface == "京都" for t in r.tokens)


@pytest.mark.parametrize("model", PITCH_MODELS)
def test_forced_accent(
    model: str, get_analyzer: Callable[[str], Analyzer], invariants: Invariants
) -> None:
    from pymecari import ReadingOverride

    a = get_analyzer(model)
    pron = "はし"
    for accent in (0, 1, 2):
        text = "端を歩く。"
        r = a.analyze_with(text, [ReadingOverride(0, 1, pron, accent)])
        invariants(r, text)
        part = r.tokens[0].pron_parts[0]
        assert (part.pron, part.accent_type) == (pron, accent)
    with pytest.raises(ValueError, match="moras"):
        a.analyze_with("端を歩く。", [ReadingOverride(0, 1, "はし", 3)])


def test_accent_ignored_without_pitch(get_analyzer: Callable[[str], Analyzer]) -> None:
    from pymecari import ReadingOverride

    a = get_analyzer("readings")
    r = a.analyze_with("端を歩く。", [ReadingOverride(0, 1, "はし", 2)])
    assert r.pron.startswith("はし")
    assert not r.has_pitch_accent


def test_whitespace_and_offsets_are_kept(analyzer: Analyzer, invariants: Invariants) -> None:
    from pymecari import ReadingOverride

    for text, span in [
        ("今日は    晴れ\tです。  ", (7, 9)),
        ("  前後に空白  ", (2, 4)),
        ("今日は　晴れです", (4, 6)),
        ("{括弧}と#記号\\です", (1, 3)),
        ("ｶﾞｷﾞｸﾞ漢字", (6, 8)),
        ("😀絵文字です", (1, 4)),
    ]:
        base = analyzer.analyze(text)
        r = analyzer.analyze_with(text, [ReadingOverride(*span, "あいう")])
        invariants(r, text)
        assert r.text == text
        assert r.normalized_text == base.normalized_text
        assert "あいう" in r.pron


def test_line_breaks_are_rejected(analyzer: Analyzer) -> None:
    from pymecari import ReadingOverride

    with pytest.raises(ValueError, match="single-line"):
        analyzer.analyze_with("今日は\n晴れ", [ReadingOverride(0, 2, "きょう")])


def test_user_dictionary(analyzer: Analyzer, invariants: Invariants) -> None:
    from pymecari import ReadingOverride, UserDictionary

    d = UserDictionary({"鬼滅の刃": "きめつのやいば", "刃": "じん"})
    text = "鬼滅の刃の刃は鋭い"
    r = analyzer.analyze_with(text, dictionary=d)
    invariants(r, text)
    assert r.pron.startswith("きめつのやいばのじん")
    # An explicit override wins over the dictionary on the same characters.
    r2 = analyzer.analyze_with(text, [ReadingOverride(5, 6, "は")], dictionary=d)
    assert r2.pron.startswith("きめつのやいばのは")


def test_to_markup_and_analyze_markup(analyzer: Analyzer) -> None:
    from pymecari import ReadingOverride

    text = "今日は良い天気です。"
    markup = analyzer.to_markup(text, [ReadingOverride(0, 2, "こんにち")])
    assert markup.startswith("今日{こんにち}")
    r = analyzer.analyze_markup(markup)
    w = analyzer.analyze_with(text, [ReadingOverride(0, 2, "こんにち")])
    assert r.pron == w.pron
    assert r.text == text
    # Unannotated text is analyzed around the annotated spans ...
    part = analyzer.analyze_markup("今日{こんにち}は良い天気")
    assert part.pron.startswith("こんにち")
    assert part.pron.endswith(analyzer.analyze("天気").pron)
    # ... and serialized with the current upstream mcorpus syntax. Pitch models
    # include the official accent notation; non-pitch models use braces.
    corpus = analyzer._engine.analyze_markup_corpus("今日{こんにち}は良い天気")  # type: ignore[union-attr]
    expected = (
        "今日(^こ!んにち)は良い天気\n"
        if analyzer.model_info.has_pitch_accent
        else "今日{こんにち}は良い天気\n"
    )
    assert corpus == expected


@pytest.mark.parametrize(
    "markup", ["", "{", "今日{こんにち", "a\nb", "[ ]{sil}", "(^)", "今日{こん にち}は{}"]
)
def test_analyze_markup_bad_input_does_not_crash(analyzer: Analyzer, markup: str) -> None:
    from pymecari import AnalysisError

    with contextlib.suppress(AnalysisError):
        analyzer.analyze_markup(markup)


@pytest.mark.model("prons_pitch")
def test_inline_constraint_bounds(get_analyzer: Callable[[str], Analyzer]) -> None:
    from pymecari import AnalysisError

    analyzer = get_analyzer("prons_pitch")
    # Pronunciation length is in UTF-8 bytes. Phrase starts reserve one label.
    for invalid in ("/", "/あ", "^/あ", "あ" * 21846, "^" + "あ" * 127 + "!", "あ" * 128 + "!"):
        with pytest.raises(AnalysisError, match="INVALID_ARGUMENT"):
            analyzer.analyze_markup(f"亜({invalid})")
    for valid in ("あ" * 21845, "^" + "あ" * 126 + "!", "あ" * 127 + "!"):
        analyzer.analyze_markup(f"亜({valid})")


def test_self_override_keeps_pronunciation(analyzer: Analyzer, invariants: Invariants) -> None:
    """Overriding a token with its own pronunciation keeps the whole pronunciation.

    Token boundaries may merge where normalization rewrites a character sequence
    across them (e.g. "ー" between digits); the pronunciation string is the same.
    """
    from pymecari import ReadingOverride

    rng = random.Random(int(os.environ.get("PYMECARI_RANDOM_SEED", "20261217")))
    checked = 0
    for text in _sentences():
        if "\n" in text or "\r" in text:
            continue
        base = analyzer.analyze(text)
        toks = [
            t
            for t in base.tokens
            if t.start < t.end
            and len(t.pron_parts) == 1
            and t.pron_parts[0].pron
            and not t.pron_parts[0].is_special
        ]
        if not toks:
            continue
        t = rng.choice(toks)
        r = analyzer.analyze_with(text, [ReadingOverride(t.start, t.end, t.pron_parts[0].pron)])
        invariants(r, text)
        assert r.pron == base.pron, text
        assert r.normalized_text == base.normalized_text
        checked += 1
    assert checked > 100


def test_cli_user_dict(tmp_path: Path, get_analyzer: Callable[[str], Analyzer]) -> None:
    import json

    from pymecari import cli

    get_analyzer("prons")  # skips when the model is not cached
    d = tmp_path / "dict.tsv"
    d.write_text("# surface\tpron\n鬼滅の刃\tきめつのやいば\n", encoding="utf-8")
    src = tmp_path / "in.txt"
    src.write_text("鬼滅の刃を読む。\n今日は晴れ。\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "-m", "prons", "--user-dict", str(d)]
    assert cli.main([*args, "--fields", "pron,accent"]) == 0
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["pron"].startswith("きめつのやいば")
    assert rows[1]["pron"] == get_analyzer("prons").analyze("今日は晴れ。").pron
    out.unlink()
    assert cli.main([*args, "--fields", "pron"]) == 0
    rows2 = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert [r["pron"] for r in rows2] == [r["pron"] for r in rows]
