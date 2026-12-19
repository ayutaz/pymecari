"""JSON -> types conversion, offset mapping and accent phrase assembly."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pytest

from pymecari import AnalysisError, ModelInfo, PronPart, Token
from pymecari._convert import (
    ByteToCharMapper,
    build_accent_phrases,
    build_result,
    build_result_compact,
)

MODEL = ModelInfo(
    name="prons_pitch",
    release="models-20261217",
    sha256=None,
    path=None,
    pron_type="prons",
    has_pitch_accent=True,
)


# --------------------------------------------------------------------------- compact JSON


def test_compact_builder_maps_every_field() -> None:
    """build_result_compact passes fields positionally: every field gets its own value."""
    from dataclasses import fields

    assert [f.name for f in fields(Token)] == [
        "surface",
        "normalized_surface",
        "leading_whitespace",
        "start",
        "end",
        "byte_start",
        "byte_end",
        "norm_start",
        "norm_end",
        "norm_byte_start",
        "norm_byte_end",
        "is_semiotic",
        "semiotic_type",
        "pron_parts",
    ]
    assert [f.name for f in fields(PronPart)] == [
        "pron",
        "moras",
        "is_special",
        "is_foreign_script",
        "has_accent",
        "phrase_start",
        "accent_type",
    ]
    # Compact token: surface, normalized_surface, leading_whitespace, byte offsets
    # (orig begin/end, norm begin/end), str offsets (orig begin/end, norm begin/end),
    # is_semiotic, semiotic_type, parts [pron, flags, accent_type, moras].
    raw = [
        "ｎ",
        2,
        "\n",
        [
            [
                "s",
                "n",
                " ",
                1,
                2,
                3,
                4,
                5,
                6,
                7,
                8,
                1,
                "cardinal",
                [["あ", 4 | 8, 1, ["あ"]], ["sil", 1 | 2, 0, []]],
            ]
        ],
    ]
    result = build_result_compact(raw, "x s", MODEL)
    assert result.normalized_text == "ｎ"
    assert result.trailing_whitespace == "\n"
    assert result.has_pitch_accent
    assert result.tokens == (
        Token(
            surface="s",
            normalized_surface="n",
            leading_whitespace=" ",
            start=5,
            end=6,
            byte_start=1,
            byte_end=2,
            norm_start=7,
            norm_end=8,
            norm_byte_start=3,
            norm_byte_end=4,
            is_semiotic=True,
            semiotic_type="cardinal",
            pron_parts=(
                PronPart(
                    pron="あ",
                    moras=("あ",),
                    is_special=False,
                    is_foreign_script=False,
                    has_accent=True,
                    phrase_start=True,
                    accent_type=1,
                ),
                PronPart(
                    pron="sil",
                    moras=(),
                    is_special=True,
                    is_foreign_script=True,
                    has_accent=False,
                    phrase_start=False,
                    accent_type=None,
                ),
            ),
        ),
    )


def test_compact_builder_rejects_malformed_input() -> None:
    with pytest.raises(AnalysisError):
        build_result_compact(["", 0, "", [["too short"]]], "", MODEL)


# --------------------------------------------------------------------------- offsets


@pytest.mark.parametrize(
    "text",
    ["", "abc", "東京", "a東b京c", "😀x😀", "é́", "ｶﾞ ㈱\n½", "\U0001f468‍\U0001f469"],
)
def test_byte_to_char_matches_reference(text: str) -> None:
    data = text.encode("utf-8")
    mapper = ByteToCharMapper(text)
    boundaries = [len(text[:i].encode("utf-8")) for i in range(len(text) + 1)]
    for char_index, byte_index in enumerate(boundaries):
        assert mapper(byte_index) == char_index
    assert mapper.byte_length == len(data)


def test_byte_to_char_non_monotonic_queries() -> None:
    text = "あいうえお"
    mapper = ByteToCharMapper(text)
    assert mapper(15) == 5
    assert mapper(3) == 1  # behind the cursor: restarts, still correct
    assert mapper(9) == 3


@pytest.mark.parametrize("offset", [-1, 16, 1, 2])
def test_byte_to_char_rejects_bad_offsets(offset: int) -> None:
    mapper = ByteToCharMapper("あいうえお")  # 15 bytes; 1 and 2 are inside "あ"
    with pytest.raises(AnalysisError):
        mapper(offset)


def test_byte_to_char_is_linear() -> None:
    # 200k multibyte chars, queried in order: must not be quadratic.
    text = "あ" * 200_000
    mapper = ByteToCharMapper(text)
    for i in range(0, 600_001, 3):
        assert mapper(i) == i // 3


# --------------------------------------------------------------------------- build_result


def _check_offsets(result: Any) -> None:
    text = result.text
    data = text.encode("utf-8")
    norm = result.normalized_text
    norm_data = norm.encode("utf-8")
    for tok in result.tokens:
        assert text[tok.start : tok.end] == tok.surface
        assert data[tok.byte_start : tok.byte_end].decode("utf-8") == tok.surface
        assert norm[tok.norm_start : tok.norm_end] == tok.normalized_surface
        assert norm_data[tok.norm_byte_start : tok.norm_byte_end].decode() == tok.normalized_surface


@pytest.mark.parametrize("model", ["prons_pitch", "readings"])
def test_build_result_offsets_from_real_outputs(
    native_outputs: dict[str, Any],
    split_moras: Callable[[str], Sequence[str]],
    model: str,
) -> None:
    for text, raw in native_outputs[model]["results"].items():
        result = build_result(raw, text, MODEL, split_moras)
        assert result.text == text
        _check_offsets(result)


def test_normalization_changes_offsets(
    native_outputs: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    text = " ㈱ＡＢ  12月 "
    result = build_result(native_outputs["prons_pitch"]["results"][text], text, MODEL, split_moras)
    kabu = result.tokens[0]
    assert (kabu.surface, kabu.normalized_surface) == ("㈱", "(株)")
    assert (kabu.start, kabu.end) == (1, 2)
    assert (kabu.norm_start, kabu.norm_end) == (0, 3)
    ab = result.tokens[1]
    assert (ab.surface, ab.normalized_surface, ab.start, ab.end) == ("ＡＢ", "AB", 2, 4)
    assert ab.byte_end - ab.byte_start == 6
    assert ab.norm_byte_end - ab.norm_byte_start == 2
    assert result.tokens[2].leading_whitespace == "  "
    assert result.trailing_whitespace == " "
    # leading whitespace + surfaces + trailing whitespace rebuild the input
    rebuilt = "".join(t.leading_whitespace + t.surface for t in result.tokens)
    assert rebuilt + result.trailing_whitespace == text


def test_special_parts_and_token_pron(
    native_outputs: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    text = " ㈱ＡＢ  12月 "
    result = build_result(native_outputs["prons_pitch"]["results"][text], text, MODEL, split_moras)
    parts = result.tokens[0].pron_parts
    assert [p.pron for p in parts] == ["∅", "かぶ", "sil-s"]
    assert parts[0].is_special
    assert parts[0].moras == ()
    assert parts[0].accent_type is None
    assert parts[1].moras == ("か", "ぶ")
    assert result.tokens[0].pron == "かぶ"
    assert result.tokens[1].pron_parts[0].is_foreign_script


def test_readings_model_has_no_accent(
    native_outputs: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    text = "今日は東京へ行く"
    info = ModelInfo("readings", "models-20261217", None, None, "readings", False)
    result = build_result(native_outputs["readings"]["results"][text], text, info, split_moras)
    assert not result.has_pitch_accent
    assert result.accent_phrases == ()
    assert all(p.accent_type is None for t in result.tokens for p in t.pron_parts)
    assert "きょう" in result.pron


def test_real_output_accent_phrases(
    native_outputs: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    text = "東京に行きました。"
    result = build_result(native_outputs["prons_pitch"]["results"][text], text, MODEL, split_moras)
    got = [(p.text, p.pron, p.accent_type, p.token_indices) for p in result.accent_phrases]
    assert got == [
        ("東京に", "とーきょーに", 0, (0, 1)),
        # いき(0) + まし(1) + た(0): nucleus = 2 + 1 = 3 (いきま\\した)
        ("行きました", "いきました", 3, (2, 3, 4)),
    ]


def test_phrase_boundary_inside_token(
    native_outputs: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    text = "今日は、いい天気😀です\n½と㍻"
    result = build_result(native_outputs["prons_pitch"]["results"][text], text, MODEL, split_moras)
    phrases = result.accent_phrases
    by_pron = {p.pron: p for p in phrases}
    # "、" (sil-m) closes the phrase and belongs to no phrase
    assert by_pron["きょーわ"].text == "今日は"
    assert by_pron["きょーわ"].accent_type == 1
    # 😀 = にっこり (continues 天気's phrase) + わらう (starts a new one)
    assert by_pron["てんきにっこり"].accent_type == 3 + 1
    emoji_index = next(i for i, t in enumerate(result.tokens) if t.surface == "😀")
    assert emoji_index in by_pron["てんきにっこり"].token_indices
    assert emoji_index in by_pron["わらうです"].token_indices
    assert by_pron["わらうです"].text == "😀です"
    # ½ = に ぶん の | いち(2): the boundary is inside the token
    half = next(i for i, t in enumerate(result.tokens) if t.surface == "½")
    assert by_pron["にぶんの"].accent_type == 0
    assert by_pron["いちと"].accent_type == 2
    assert half in by_pron["にぶんの"].token_indices
    assert half in by_pron["いちと"].token_indices
    for p in phrases:
        assert text[p.start : p.end] == p.text
        assert p.accent_type is None or 0 <= p.accent_type <= len(p.moras)
        assert list(p.token_indices) == sorted(p.token_indices)


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"normalized_text": "x"},
        {"normalized_text": "x", "tokens": [{"surface": "x"}]},
        {
            "normalized_text": "あ",
            "tokens": [
                {
                    "surface": "あ",
                    "normalized_surface": "あ",
                    "orig_byte_begin": 0,
                    "orig_byte_end": 2,  # not a char boundary
                    "norm_byte_begin": 0,
                    "norm_byte_end": 3,
                }
            ],
        },
    ],
)
def test_malformed_native_output(
    raw: dict[str, Any], split_moras: Callable[[str], Sequence[str]]
) -> None:
    with pytest.raises(AnalysisError):
        build_result(raw, "あ", MODEL, split_moras)


# --------------------------------------------------------------------------- accent phrases


def _make_part(pron: str, start: bool = False, acc: int | None = 0) -> PronPart:
    special = pron in {"∅", "*"} or pron.startswith("sil")
    has_accent = acc is not None and not special
    moras: tuple[str, ...] = ()
    if not special:
        out: list[str] = []
        for ch in pron:
            if ch in "ゃゅょぁぃぅぇぉ" and out:
                out[-1] += ch
            else:
                out.append(ch)
        moras = tuple(out)
    return PronPart(
        pron=pron,
        moras=moras,
        is_special=special,
        is_foreign_script=False,
        has_accent=has_accent,
        phrase_start=start and has_accent,
        accent_type=acc if has_accent else None,
    )


def _tokens(*specs: tuple[str, list[PronPart]]) -> tuple[str, tuple[Token, ...]]:
    text = ""
    tokens = []
    for surface, parts in specs:
        start = len(text)
        text += surface
        b0 = len(text[:start].encode())
        b1 = len(text.encode())
        tokens.append(
            Token(
                surface=surface,
                normalized_surface=surface,
                leading_whitespace="",
                start=start,
                end=len(text),
                byte_start=b0,
                byte_end=b1,
                norm_start=start,
                norm_end=len(text),
                norm_byte_start=b0,
                norm_byte_end=b1,
                is_semiotic=False,
                semiotic_type=None,
                pron_parts=tuple(parts),
            )
        )
    return text, tuple(tokens)


def _summary(text: str, tokens: tuple[Token, ...]) -> list[tuple[str, int | None, tuple[int, ...]]]:
    return [(p.pron, p.accent_type, p.token_indices) for p in build_accent_phrases(text, tokens)]


def test_nucleus_in_first_part() -> None:
    text, toks = _tokens(
        ("グレブ", [_make_part("ぐれぶ", start=True, acc=2)]), ("さん", [_make_part("さん")])
    )
    assert _summary(text, toks) == [("ぐれぶさん", 2, (0, 1))]


def test_nucleus_in_later_part_is_offset_by_previous_moras() -> None:
    text, toks = _tokens(
        ("ドクター", [_make_part("どくたー", start=True, acc=0)]),
        ("カー", [_make_part("かー", acc=1)]),
    )
    assert _summary(text, toks) == [("どくたーかー", 5, (0, 1))]


def test_only_first_nucleus_counts() -> None:
    text, toks = _tokens(
        ("あ", [_make_part("あめ", start=True, acc=1)]), ("い", [_make_part("いと", acc=2)])
    )
    assert _summary(text, toks) == [("あめいと", 1, (0, 1))]


def test_heiban_vs_no_information() -> None:
    text, toks = _tokens(("東京", [_make_part("とーきょー", start=True, acc=0)]))
    assert _summary(text, toks) == [("とーきょー", 0, (0,))]
    text, toks = _tokens(("x", [_make_part("えっくす", acc=None)]))
    assert _summary(text, toks) == [("えっくす", None, (0,))]


def test_part_without_accent_before_nucleus_makes_phrase_unknown() -> None:
    # これは<word over the accent limit>です (one phrase in prons_pitch): the
    # part without accent information could hold the fall -> None, not 0.
    text, toks = _tokens(
        ("これ", [_make_part("これ", start=True, acc=0)]),
        ("は", [_make_part("わ", acc=0)]),
        ("Anti", [_make_part("あんち", acc=None)]),
        ("です", [_make_part("です", acc=0)]),
    )
    assert _summary(text, toks) == [("これわあんちです", None, (0, 1, 2, 3))]
    # A nucleus found only after that part is not used either.
    text, toks = _tokens(
        ("東京", [_make_part("とーきょー", start=True, acc=0)]),
        ("x", [_make_part("えっくす", acc=None)]),
        ("か", [_make_part("かー", acc=1)]),
    )
    assert _summary(text, toks) == [("とーきょーえっくすかー", None, (0, 1, 2))]


def test_nucleus_before_part_without_accent_is_kept() -> None:
    text, toks = _tokens(
        ("これ", [_make_part("これ", start=True, acc=1)]),
        ("Anti", [_make_part("あんち", acc=None)]),
        ("です", [_make_part("です", acc=0)]),
    )
    assert _summary(text, toks) == [("これあんちです", 1, (0, 1, 2))]


def test_part_without_accent_and_without_kana_keeps_the_accent() -> None:
    # No kana mora -> nothing whose pitch is unknown.
    text, toks = _tokens(
        ("これ", [_make_part("これ", start=True, acc=0)]),
        ("abc", [_make_part("abc", acc=None)]),
        ("です", [_make_part("です", acc=1)]),
    )
    assert _summary(text, toks) == [("これabcです", 3, (0, 1, 2))]


def test_pause_closes_phrase_and_empty_pron_is_ignored() -> None:
    text, toks = _tokens(
        ("今日", [_make_part("きょー", start=True, acc=1)]),
        ("、", [_make_part("sil-s")]),
        ("ジャン", [_make_part("じゃん", start=False, acc=1)]),  # implicit start after pause
        ("＝", [_make_part("∅")]),
        ("に", [_make_part("に", acc=0)]),
        ("ニ", [_make_part("に", start=True, acc=0)]),
    )
    assert _summary(text, toks) == [
        ("きょー", 1, (0,)),
        ("じゃんに", 1, (2, 3, 4)),  # ∅ token inside the range is included
        ("に", 0, (5,)),
    ]


def test_unknown_star_closes_phrase() -> None:
    text, toks = _tokens(
        ("あ", [_make_part("あ", start=True, acc=0)]),
        ("?", [_make_part("*")]),
        ("い", [_make_part("い", acc=0)]),
    )
    assert _summary(text, toks) == [("あ", 0, (0,)), ("い", 0, (2,))]


def test_boundary_inside_token_puts_token_in_both_phrases() -> None:
    text, toks = _tokens(
        ("½", [_make_part("に", start=True), _make_part("ぶん", start=True, acc=1)]),
        ("と", [_make_part("と")]),
    )
    phrases = build_accent_phrases(text, toks)
    assert [(p.pron, p.accent_type, p.token_indices, p.text) for p in phrases] == [
        ("に", 0, (0,), "½"),
        ("ぶんと", 1, (0, 1), "½と"),
    ]


def test_non_kana_moras_are_not_counted() -> None:
    part = PronPart(
        pron="aきょ",
        moras=("a", "きょ"),
        is_special=False,
        is_foreign_script=True,
        has_accent=True,
        phrase_start=True,
        accent_type=1,
    )
    text, toks = _tokens(("x", [part]))
    (phrase,) = build_accent_phrases(text, toks)
    assert phrase.moras == ("きょ",)
    assert phrase.accent_type == 1
    assert phrase.pron == "aきょ"


def test_nucleus_is_clamped_to_part_length() -> None:
    text, toks = _tokens(("x", [_make_part("あい", start=True, acc=9)]))
    assert _summary(text, toks) == [("あい", 2, (0,))]


def test_no_tokens() -> None:
    assert build_accent_phrases("", ()) == ()
