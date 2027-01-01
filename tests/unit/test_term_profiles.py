"""Boundary, ranking and original text coordinates."""

from pathlib import Path

import pytest

from pymecari import ContextDictionary, ContextRule, ReadingOverride


@pytest.mark.parametrize(
    ("word", "line"),
    [
        ("3.5ドル", "13.5ドル"),
        ("3.5ドル", "０．3.5ドル"),
        ("X100", "X1000"),
        ("X100", "ＡX100"),
        ("API", "APIv2"),
        ("1日", "11日"),
        ("500円", "12,500円"),
        ("4月1日", "14月1日"),
        ("3本", "３3本"),
        ("ABC", "ABC_DEF"),
    ],
)
def test_do_not_force_substrings(word: str, line: str) -> None:
    assert not ContextDictionary([ContextRule(word, "よみ")]).find(line)


def test_nfkc_offsets_and_roundtrip(tmp_path: Path) -> None:
    words = ContextDictionary(
        [
            ContextRule("ガス", "がす"),
            ContextRule("X100", "えっくすひゃく"),
            ContextRule("株式会社", "かぶしきがいしゃ"),
            ContextRule("株", "かぶ"),
        ],
        normalize=True,
    )
    line = "🗾ｶﾞｽとＸ１００は㍿"
    assert words.find(line) == [
        ReadingOverride(1, 4, "がす"),
        ReadingOverride(5, 9, "えっくすひゃく"),
        ReadingOverride(10, 11, "かぶしきがいしゃ"),
    ]
    assert ContextDictionary.load(words.save(tmp_path / "test.context.json")).find(
        line
    ) == words.find(line)
    assert not ContextDictionary([ContextRule("株", "かぶ")], normalize=True).find("㍿")
    assert not words.find("ＡＸ１００")


def test_profile_priority_and_literal_escape() -> None:
    d = ContextDictionary(
        [ContextRule("API", "えーぴーあい"), ContextRule("API", "あぴ", priority=2)]
    )
    assert d.find("API")[0].pron == "あぴ"
    assert ContextDictionary([ContextRule("API", "あぴ", boundary=False)]).find("APIs")
    assert not ContextDictionary([ContextRule("API", "あぴ")]).find("APIs")
