"""Many kinds of input text, checked with structural invariants on all models.

Exact readings are asserted only where they are unambiguous.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult

Invariants = Callable[["AnalysisResult", str], None]

_PARAGRAPH = (
    "吾輩は猫である。名前はまだ無い。どこで生れたかとんと見当がつかぬ。"
    "何でも薄暗いじめじめした所でニャーニャー泣いていた事だけは記憶している。"
    "2026年12月15日（火）午前10時30分、東京都千代田区で会議が開かれ、"
    "参加費は1,500円でした。Pythonでmecariを使ってみよう！😀\n"
)

INPUTS: dict[str, str] = {
    # ordinary sentences
    "plain": "今日はいい天気です。",
    "plain_question": "明日は晴れますか？",
    "multi_sentence": "雨が降ってきた。傘を持っていこう。",
    # reading disambiguation
    "kyou_wa": "今日は晴れです",
    "nihon": "日本に行きます",
    "nihon_two": "鉛筆を二本ください",
    "nihon_both": "日本で二本買った",
    "namamono": "生物の授業で生物を扱う",
    # places and people
    "place": "大阪府吹田市と北海道札幌市",
    "place_rare": "京都の太秦と奈良の飛鳥",
    "person": "夏目漱石と芥川龍之介",
    "person_modern": "山田太郎さんと佐藤花子さん",
    # numbers, dates, times, money, counters
    "number": "123",
    "number_big": "12345678901234567890",
    "number_comma": "1,234,567",
    "number_decimal": "3.14159",
    "number_negative": "-42",
    "number_fullwidth": "１２３",
    "kanji_number": "三百六十五",
    "date": "2026年12月15日",
    "date_slash": "2026/12/15",
    "date_era": "令和8年12月15日",
    "time": "午前10時30分",
    "time_colon": "10:30",
    "money": "1,500円",
    "money_yen_sign": "¥1500",
    "money_dollar": "$100",
    "counter_hon": "3本",
    "counter_hiki": "6匹",
    "counter_nin": "1人と2人",
    "counter_kai": "3階と3回",
    "percent": "50%",
    "phone": "03-1234-5678",
    # English and mixed alphanumerics
    "english": "Hello world",
    "english_in_ja": "Pythonでプログラミング",
    "alnum": "ABC123xyz",
    "acronym": "NHKとJR東日本",
    "version": "iPhone15 Pro",
    "url": "https://example.com/path?q=1",
    "email": "user@example.com",
    # emoji
    "emoji": "😀",
    "emoji_in_text": "楽しい😀ね",
    "emoji_zwj": "👨\u200d👩\u200d👧",
    "emoji_flag": "🇯🇵",
    "emoji_skin_tone": "👍🏽",
    "emoji_keycap": "1\ufe0f\u20e3",
    # full/half width
    "fullwidth_alnum": "ＡＢＣ１２３",
    "halfwidth_kana": "ｶﾀｶﾅ",
    "halfwidth_dakuten": "ｶﾞｷﾞｸﾞ",
    "fullwidth_space": "今日は\u3000晴れ",
    "fullwidth_symbols": "！？＃＄％",
    # special unicode
    "combining_dakuten": "か\u3099き\u3099",
    "combining_latin": "cafe\u0301",
    "ivs": "葛\U000e0100城市",
    "svs": "辻\ufe00",
    "surrogate_pair": "𠮷野家で𩸽を食べた",
    "zero_width_space": "今日\u200bは",
    "zero_width_joiner": "今日\u200dは",
    "bom": "\ufeff今日は",
    "word_joiner": "今日\u2060は",
    "rtl_arabic": "مرحبا",
    "rtl_hebrew": "שלום עולם",
    "rtl_override": "abc\u202edef",
    "mixed_rtl_ja": "日本語とالعربية",
    "private_use": "\ue000",
    "replacement_char": "\ufffd",
    "nul": "今日\x00は",
    "control": "今日\x07は\x1b",
    # whitespace / empty
    "empty": "",
    "space": " ",
    "spaces": "   ",
    "tab": "\t",
    "ideographic_space": "\u3000",
    "newline": "\n",
    "newlines_inside": "今日は\n晴れ\n\nです",
    "crlf": "今日は\r\n晴れ",
    "leading_trailing_ws": "  今日は晴れ  ",
    "only_punct": "。、！？",
    # unknown words
    "unknown_kanji": "龘靐齉",
    "unknown_katakana": "ヴォヴァヴィ",
    "unknown_word": "ほげふがぴよ",
    "nonsense_latin": "xqzvbnm",
    "repeated_char": "ー" * 50,
    # long text (several thousand characters)
    "long": _PARAGRAPH * 30,
}

# Inputs whose characters change count under normalization.
NORMALIZATION_INPUTS: dict[str, str] = {
    "circled_kabu": "㈱山田商事",
    "vulgar_fraction": "½と¼",
    "fullwidth_alnum": "ＡＢＣ１２３",
    "consecutive_spaces": "今日は    晴れ     です",
    "halfwidth_dakuten": "ｶﾞｷﾞ",
    "era_square": "㍻元年",
    "square_unit": "㌔と㍉",
    "roman_numeral": "Ⅻ章",
    "ligature": "ﬁle",
    "mixed": "㈱ＡＢＣの½は㍻ｶﾞｷﾞ  です",
}


@pytest.mark.parametrize("text", list(INPUTS.values()), ids=list(INPUTS.keys()))
def test_invariants(analyzer: Analyzer, text: str, invariants: Invariants) -> None:
    invariants(analyzer.analyze(text), text)


@pytest.mark.parametrize(
    "text", list(NORMALIZATION_INPUTS.values()), ids=list(NORMALIZATION_INPUTS.keys())
)
def test_normalization_offsets(analyzer: Analyzer, text: str, invariants: Invariants) -> None:
    result = analyzer.analyze(text)
    invariants(result, text)
    assert result.tokens


def test_normalization_changes_text(get_analyzer: Callable[[str], Analyzer]) -> None:
    """At least one of the normalization inputs is changed by normalization."""
    analyzer = get_analyzer("prons_pitch")
    changed = [
        key
        for key, text in NORMALIZATION_INPUTS.items()
        if analyzer.analyze(text).normalized_text != text
    ]
    assert changed


def test_empty_input(analyzer: Analyzer) -> None:
    result = analyzer.analyze("")
    assert result.tokens == ()
    assert result.trailing_whitespace == ""
    assert result.pron == ""
    assert result.accent_phrases == ()


@pytest.mark.parametrize("text", [" ", "   ", "\t", "\n", "\u3000", " \n\t "])
def test_whitespace_only(analyzer: Analyzer, text: str, invariants: Invariants) -> None:
    result = analyzer.analyze(text)
    invariants(result, text)
    assert all(not t.surface.strip() for t in result.tokens)


def test_long_text(get_analyzer: Callable[[str], Analyzer], invariants: Invariants) -> None:
    text = INPUTS["long"]
    assert len(text) > 3000
    result = get_analyzer("prons_pitch").analyze(text)
    invariants(result, text)
    assert len(result.tokens) > 1000


# --------------------------------------------------------------------------- #
# Readings that are unambiguous.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("model", "text", "expected"),
    [
        ("prons", "今日はいい天気です", "きょー"),
        ("prons_pitch", "今日はいい天気です", "きょー"),
        ("readings", "今日はいい天気です", "きょう"),
        ("readings_pitch", "今日はいい天気です", "きょう"),
        ("readings", "今日はいい天気です", "てんき"),
        ("prons", "今日はいい天気です", "てんき"),
        # models-20261223 restores the official にほん reading for this context.
        ("readings", "鉛筆を二本ください", "にほん"),
        ("prons", "鉛筆を二本ください", "にほん"),
        ("readings", "123", "ひゃく"),
        ("prons", "123", "ひゃく"),
        ("readings", "東京都", "とうきょう"),
        ("prons", "東京都", "とーきょー"),
    ],
)
def test_known_readings(
    get_analyzer: Callable[[str], Analyzer], model: str, text: str, expected: str
) -> None:
    pron = get_analyzer(model).analyze(text).pron
    assert expected in pron, pron


@pytest.mark.model("prons", "readings")
def test_prons_particle_wa(get_analyzer: Callable[[str], Analyzer]) -> None:
    """The topic particle は is pronounced わ (readings keep は)."""
    tokens = get_analyzer("prons").analyze("今日は晴れです").tokens
    wa = [t for t in tokens if t.surface == "は"]
    assert wa
    assert wa[0].pron == "わ"
    reading = get_analyzer("readings").analyze("今日は晴れです").tokens
    assert [t.pron for t in reading if t.surface == "は"] == ["は"]


# --------------------------------------------------------------------------- #
# One token, several pronunciation parts.
# --------------------------------------------------------------------------- #

MULTI_PART_CANDIDATES = (
    "123",
    "2026年12月15日",
    "12345",
    "1,500円",
    "10:30",
    "3.14",
    "午前10時30分",
    "2026/12/15",
    "第123回",
    "03-1234-5678",
    "50%",
    "1984年",
)


def _multi_part_tokens(analyzer: Analyzer) -> list[tuple[str, str, list[str]]]:
    found = []
    for text in MULTI_PART_CANDIDATES:
        for tok in analyzer.analyze(text).tokens:
            if len(tok.pron_parts) > 1:
                found.append((text, tok.surface, [p.pron for p in tok.pron_parts]))
    return found


@pytest.mark.parametrize("model", ["prons_pitch", "readings"])
def test_token_with_multiple_pron_parts(
    get_analyzer: Callable[[str], Analyzer], model: str, invariants: Invariants
) -> None:
    analyzer = get_analyzer(model)
    found = _multi_part_tokens(analyzer)
    assert found, f"no token with >1 pron_parts among {MULTI_PART_CANDIDATES}"
    for text, _surface, _parts in found:
        invariants(analyzer.analyze(text), text)


@pytest.mark.model("readings")
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="Mecari models-20261226 splits 目下 into もく + か in this context",
)
def test_mokka_reading(get_analyzer: Callable[[str], Analyzer]) -> None:
    assert get_analyzer("readings").reading("目下の課題は人手不足だ。").startswith("もっか")


@pytest.mark.model("readings")
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("3品", "さんぴん"),
        ("3柱", "みはしら"),
        ("一億二千万円", "いちおくにせんまんえん"),
        ("3.5ドル", "さんどるごじゅっせんと"),
        ("六十六・五", "ろくじゅうろくてんご"),
    ],
)
def test_numeral_readings(
    get_analyzer: Callable[[str], Analyzer], text: str, expected: str
) -> None:
    assert get_analyzer("readings").reading(text) == expected
