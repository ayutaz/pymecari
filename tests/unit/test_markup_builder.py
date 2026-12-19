"""Unit tests of pymecari._markup (pure Python: no native library, no model)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pymecari import ReadingOverride, UserDictionary
from pymecari._markup import (
    _Unit,
    build_markup,
    escape,
    make_consistent,
    normalize_overrides,
    remap_compact,
)

R = ReadingOverride


def test_escape() -> None:
    assert escape("今日は") == "今日は"
    assert escape("{a}(b)[c]<d>#e\\") == "\\{a\\}\\(b\\)\\[c\\]\\<d\\>\\#e\\\\"


def test_normalize_overrides_sorts_trims_and_accepts_tuples() -> None:
    text = "今日は 晴れ"
    out = normalize_overrides(text, [(3, 6, "はれ"), R(0, 2, "きょう", 1)])
    assert out == [R(0, 2, "きょう", 1), R(4, 6, "はれ")]


@pytest.mark.parametrize(
    ("override", "exc"),
    [
        (R(0, 0, "あ"), ValueError),
        (R(2, 1, "あ"), ValueError),
        (R(0, 99, "あ"), ValueError),
        (R(-1, 1, "あ"), ValueError),
        (R(0, 1, ""), ValueError),
        (R(0, 1, "あ い"), ValueError),
        (R(0, 1, "{あ}"), ValueError),
        (R(0, 1, "あ!"), ValueError),
        (R(0, 1, "*"), ValueError),
        (R(0, 1, "∅"), ValueError),
        (R(0, 1, "あ", -1), ValueError),
        (R(0, 1, "あ", True), ValueError),  # type: ignore[arg-type]
        (R(3, 4, "あ"), ValueError),  # whitespace only
        (R(0, 1.0, "あ"), TypeError),  # type: ignore[arg-type]
        ((0, 1), TypeError),
        ("x", TypeError),
    ],
)
def test_normalize_overrides_rejects(override: object, exc: type[Exception]) -> None:
    with pytest.raises(exc):
        normalize_overrides("今日は 晴れ", [override])


def test_normalize_overrides_rejects_overlaps_and_line_breaks() -> None:
    with pytest.raises(ValueError, match="overlap"):
        normalize_overrides("今日は晴れ", [R(0, 2, "きょう"), R(1, 3, "あ")])
    with pytest.raises(ValueError, match="line break"):
        normalize_overrides("今日\nは", [R(0, 4, "きょうは")])


def test_build_markup_whitespace_and_index() -> None:
    text = "  今日は   晴れ\t"
    units = [_Unit(2, 4, "{きょー}"), _Unit(4, 5, "{わ}"), _Unit(8, 10, "{はれ}")]
    markup, index = build_markup(text, units)
    # Leading whitespace dropped, the run of spaces becomes one, trailing dropped.
    assert markup == "今日{きょー}は{わ} 晴れ{はれ}"
    assert [text[i] for i in index] == list("今日は 晴れ")
    assert index == [2, 3, 4, 7, 8, 9]  # the space maps to the last whitespace of the run


def test_build_markup_keeps_non_whitespace_gaps_and_escapes() -> None:
    text = "a\u200b{b}"
    markup, index = build_markup(text, [_Unit(0, 1, "{え}"), _Unit(2, 5, "{び}")])
    assert markup == "a{え}\u200b\\{b\\}{び}"
    assert index == [0, 1, 2, 3, 4]


def test_make_consistent_merges_until_normalization_agrees() -> None:
    # Toy normalization: "ー" between two digits becomes "の".
    import re

    def norm(s: str) -> str:
        return re.sub(r"(?<=\d)ー(?=\d)", "の", s)

    text = "1ー2です"
    units = [
        _Unit(0, 1, "{いち}"),
        _Unit(1, 2, "{の}"),
        _Unit(2, 3, "{に}"),
        _Unit(3, 5, "{です}"),
    ]
    merged = make_consistent(text, units, norm)
    assert [(u.start, u.end) for u in merged] == [(0, 3), (3, 5)]
    assert merged[0].annotation == "{いち の に}"
    # Unchanged when already consistent.
    assert make_consistent("ab", [_Unit(0, 1, "{a}"), _Unit(1, 2, "{b}")], norm) == [
        _Unit(0, 1, "{a}"),
        _Unit(1, 2, "{b}"),
    ]
    # An override with accent marks is never merged.
    with pytest.raises(ValueError, match="accent_type"):
        make_consistent(
            text, [_Unit(0, 2, "(^いち!の)", fixed=True), _Unit(2, 5, "{にです}")], norm
        )


def test_remap_compact_maps_offsets_back() -> None:
    text = "  今日は   晴れ\t"
    _markup, index = build_markup(
        text, [_Unit(2, 4, "{きょー}"), _Unit(4, 5, "{わ}"), _Unit(8, 10, "{はれ}")]
    )
    # Compact tokens on the markup text "今日は 晴れ" (code point offsets 7, 8).
    raw = [
        "今日は 晴れ",
        2,
        "",
        [
            ["今日", "今日", "", 0, 6, 0, 6, 0, 2, 0, 2, 0, "", []],
            ["は", "は", "", 6, 9, 6, 9, 2, 3, 2, 3, 0, "", []],
            ["晴れ", "晴れ", " ", 10, 16, 10, 16, 4, 6, 4, 6, 0, "", []],
        ],
    ]
    out = remap_compact(raw, text, index)
    toks = out[3]
    assert [(t[0], t[2], t[7], t[8]) for t in toks] == [
        ("今日", "  ", 2, 4),
        ("は", "", 4, 5),
        ("晴れ", "   ", 8, 10),
    ]
    assert out[2] == "\t"
    assert (toks[0][3], toks[0][4]) == (2, 8)  # UTF-8 byte offsets in the original text
    # Normalized offsets are left alone.
    assert toks[2][5:7] == [10, 16]
    assert "".join(t[2] + t[0] for t in toks) + out[2] == text


def test_user_dictionary_find_leftmost_longest() -> None:
    d = UserDictionary({"東京": "とーきょー", "東京都": ("とーきょーと", 3), "都庁": "とちょー"})
    assert len(d) == 3
    assert "東京都" in d
    assert d.find("東京都庁と東京") == [
        R(0, 3, "とーきょーと", 3),
        R(5, 7, "とーきょー"),
    ]
    assert d.find("") == []
    d.add("東京", "とうきょう", 0)
    assert d.find("東京") == [R(0, 2, "とうきょう", 0)]
    assert sorted(d)[0] == ("東京", "とうきょう", 0)
    assert repr(d) == "UserDictionary(3 entries)"


def test_user_dictionary_from_tuples_and_rejects() -> None:
    d = UserDictionary([("刃", "やいば"), ("鬼", "おに", 2)])
    assert d.find("鬼の刃") == [R(0, 1, "おに", 2), R(2, 3, "やいば")]
    for bad in [("", "あ"), (" a", "あ"), ("a\nb", "あ"), ("a", ""), ("a", "あ い")]:
        with pytest.raises(ValueError, match="invalid"):
            UserDictionary([bad])


def test_user_dictionary_load(tmp_path: Path) -> None:
    p = tmp_path / "dict.tsv"
    p.write_text(
        "# comment\n\n鬼滅の刃\tきめつのやいば\n刃\tじん\t1\n炭治郎\tたんじろー\t\n",
        encoding="utf-8",
    )
    d = UserDictionary.load(p)
    assert list(d) == [
        ("鬼滅の刃", "きめつのやいば", None),
        ("刃", "じん", 1),
        ("炭治郎", "たんじろー", None),
    ]
    p.write_text("a\tb\tc\td\n", encoding="utf-8")
    with pytest.raises(ValueError, match=":1:"):
        UserDictionary.load(p)
    p.write_text("a\tあ\tx\n", encoding="utf-8")
    with pytest.raises(ValueError, match="integer"):
        UserDictionary.load(p)


def test_make_consistent_drops_units_normalization_deletes() -> None:
    def norm(s: str) -> str:
        return s.replace("\u00ad", "")

    text = "ab\u00adc"
    units = [_Unit(0, 1, "{a}"), _Unit(1, 2, "{b}"), _Unit(2, 3, "{}"), _Unit(3, 4, "{c}")]
    assert [(u.start, u.end) for u in make_consistent(text, units, norm)] == [
        (0, 1),
        (1, 2),
        (3, 4),
    ]
    markup, _ = build_markup(text, make_consistent(text, units, norm))
    assert markup == "a{a}b{b}\u00adc{c}"
    with pytest.raises(ValueError, match="deletes"):
        make_consistent(text, [_Unit(2, 3, "{あ}", override=True)], norm)


def test_information_separators_are_not_whitespace() -> None:
    # U+001C..U+001F are str.isspace() but Mecari's normalization keeps them.
    text = "a\x1cb c"
    markup, index = build_markup(
        text, [_Unit(0, 1, "{え}"), _Unit(2, 3, "{び}"), _Unit(4, 5, "{し}")]
    )
    assert markup == "a{え}\x1cb{び} c{し}"
    assert index == [0, 1, 2, 3, 4]
    assert normalize_overrides("\x1c", [R(0, 1, "あ")]) == [R(0, 1, "あ")]


def test_build_markup_keeps_a_tail_normalization_keeps() -> None:
    text = "a{x}\x1d  "
    markup, index = build_markup(text, [_Unit(0, 1, "{え}")])
    assert markup == "a{え}\\{x\\}\x1d"
    assert index == [0, 1, 2, 3, 4]
    # A tail that normalization deletes entirely is dropped.
    markup, index = build_markup(
        "a\u202b", [_Unit(0, 1, "{え}")], lambda s: s.replace("\u202b", "")
    )
    assert (markup, index) == ("a{え}", [0])


def _find_reference(entries: dict[str, str], text: str) -> list[tuple[int, int, str]]:
    """The matching rule of UserDictionary.find: leftmost, then longest, no overlaps."""
    out, i = [], 0
    by_len = sorted(entries, key=len, reverse=True)
    while i < len(text):
        for s in by_len:
            if text.startswith(s, i):
                out.append((i, i + len(s), entries[s]))
                i += len(s)
                break
        else:
            i += 1
    return out


def test_user_dictionary_find_matches_the_reference_rule() -> None:
    import random

    rng = random.Random(1234)
    alphabet = "東京都庁大阪府あいうアイ12"
    for _ in range(200):
        entries = {
            "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 5))): "よみ"
            for _ in range(rng.randint(1, 30))
        }
        d = UserDictionary(entries)
        for _ in range(5):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
            got = [(o.start, o.end, o.pron) for o in d.find(text)]
            assert got == _find_reference(entries, text), (entries, text)


def test_user_dictionary_replacing_an_entry_keeps_one_length() -> None:
    d = UserDictionary([("京都", "きょーと"), ("京都", "みやこ", 1)])
    assert len(d) == 1
    assert [(o.start, o.end, o.pron, o.accent_type) for o in d.find("京都京都")] == [
        (0, 2, "みやこ", 1),
        (2, 4, "みやこ", 1),
    ]
