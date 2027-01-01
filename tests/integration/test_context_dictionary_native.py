"""Context-dependent pronunciations with real models and preprocessing workers."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer, ContextDictionary

pytestmark = pytest.mark.model("prons_pitch")


def _rules() -> ContextDictionary:
    from pymecari import ContextDictionary, ContextRule

    return ContextDictionary(
        [
            ContextRule("目下", "もっか", right="の課題"),
            ContextRule("目下", "めした", right="の人"),
            ContextRule("人気", "ひとけ", left="夜道に"),
            ContextRule("人気", "にんき", left="漫画は"),
        ]
    )


def test_context_native_and_explicit_override(get_analyzer: Callable[[str], Analyzer]) -> None:
    a = get_analyzer("prons_pitch")
    d = _rules()
    for text, wanted in [
        ("目下の課題", "もっかのかだい"),
        ("目下の人", "めしたのひと"),
        ("夜道に人気がない。", "よみちにひとけがない"),
        ("この漫画は人気がない。", "このまんがわにんきがない"),
    ]:
        forced = a.analyze_with(text, dictionary=d)
        assert forced.pron == wanted
        assert forced.text == text
        assert a.analyze_markup(a.to_markup(text, dictionary=d)).pron == wanted
    assert a.analyze_with("目下の人", [(0, 2, "もっか")], dictionary=d).pron == "もっかのひと"
    assert a.analyze_with("今日は晴れ。", dictionary=d) == a.analyze("今日は晴れ。")


def test_context_preprocess_workers(tmp_path: Path) -> None:
    import subprocess
    import sys

    rules = _rules().save(tmp_path / "words.context.json")
    src = tmp_path / "in.txt"
    src.write_text("目下の課題\n目下の人\n夜道に人気がない。\n" * 100, encoding="utf-8")
    outputs = []
    for workers in (1, 2):
        out = tmp_path / f"out-{workers}.jsonl"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pymecari",
                "preprocess",
                str(src),
                "-o",
                str(out),
                "--offline",
                "--workers",
                str(workers),
                "--user-dict",
                str(rules),
                "--fields",
                "pron,accent",
                "-t",
                "1",
            ],
            check=True,
            timeout=120,
        )
        outputs.append(out.read_bytes())
    assert outputs[0] == outputs[1]
    assert [json.loads(line)["pron"] for line in outputs[0].splitlines()] == [
        "もっかのかだい",
        "めしたのひと",
        "よみちにひとけがない",
    ] * 100
