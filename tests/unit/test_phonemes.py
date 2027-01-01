"""Unit tests for pymecari.phonemes (no native library or model needed).

Results are built from small duck-typed objects that carry only the fields the
phonemes module reads (the contract fields of pymecari.types).  Expected
prosody strings marked "pyopenjtalk" were produced by running piper-plus'
algorithm on pyopenjtalk-plus 0.4.1 labels for the same sentence, with the
same accent phrases and nuclei.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[2] / "src" / "pymecari" / "phonemes.py"


def _load_phonemes() -> types.ModuleType:
    # Import the module file directly: pymecari/__init__ may load the native
    # library, which these tests must not require.
    try:
        from pymecari import phonemes

        return phonemes
    except Exception:
        spec = importlib.util.spec_from_file_location("_pymecari_phonemes", _SRC)
        assert spec is not None
        assert spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod


ph = _load_phonemes()


def sp(s: str) -> list[str]:
    return s.split()


# --------------------------------------------------------------------------- fakes


@dataclass(frozen=True)
class Part:
    pron: str
    phrase_start: bool = False
    accent_type: int | None = 0
    has_accent: bool = True
    is_special: bool = False


@dataclass(frozen=True)
class Tok:
    pron_parts: tuple[Part, ...]


@dataclass(frozen=True)
class Res:
    text: str
    tokens: tuple[Tok, ...]
    has_pitch_accent: bool = True
    extra: dict[str, object] = field(default_factory=dict)


def res(text: str, *parts: Part, pitch: bool = True) -> Res:
    """One token per part (enough for the phonemes module)."""
    return Res(text=text, tokens=tuple(Tok((p,)) for p in parts), has_pitch_accent=pitch)


def start(pron: str, accent: int = 0) -> Part:
    return Part(pron, phrase_start=True, accent_type=accent)


def cont(pron: str, accent: int = 0) -> Part:
    return Part(pron, phrase_start=False, accent_type=accent)


def sil(pron: str = "sil-s") -> Part:
    return Part(pron, has_accent=False, accent_type=None, is_special=True)


# 東京へ行きます: [とーきょー][え] / [いき][ます: nucleus 1 in the part = 3 in the phrase]
TOKYO = res("東京へ行きます", start("とーきょー"), cont("え"), start("いき"), cont("ます", 1))

# 今日はいい天気ですね。散歩しましょうか？
KYOU = res(
    "今日はいい天気ですね。散歩しましょうか？",
    start("きょー", 1),
    cont("わ"),
    start("いい"),
    start("てんき", 1),
    cont("です"),
    cont("ね"),
    sil("sil-m"),
    start("さんぽ"),
    cont("し"),
    cont("ましょ", 2),
    cont("ー"),
    cont("か"),
)


# --------------------------------------------------------------------------- kana


@pytest.mark.parametrize(
    ("kana", "expected"),
    [
        ("とーきょー", "t o o ky o o"),
        ("トーキョー", "t o o ky o o"),
        ("がっこー", "g a cl k o o"),
        ("こんにちわ", "k o N n i ch i w a"),
        ("しゃしゅしぇしょ", "sh a sh u sh e sh o"),
        ("じゃじゅじぇじょぢづ", "j a j u j e j o j i z u"),
        ("ちゃちゅちぇちょつ", "ch a ch u ch e ch o ts u"),
        ("ツァツィツェツォ", "ts a ts i ts e ts o"),
        ("ティディトゥドゥ", "t i d i t u d u"),
        ("テュデュ", "ty u dy u"),
        ("ファフィフフェフォ", "f a f i f u f e f o"),
        ("ヴァヴィヴヴェヴォ", "v a v i v u v e v o"),
        ("ウィウェウォイェ", "w i w e w o y e"),
        ("スィズィ", "s i z i"),
        ("ヲヰヱヶ", "o i e k e"),
        ("クヮグヮ", "kw a gw a"),
        ("りゃみゅにょぴゃびゅひょぎゃきょ", "ry a my u ny o py a by u hy o gy a ky o"),
        ("ゔぁ", "v a"),
        ("ンー", "N N"),  # OpenJTalk repeats the previous phoneme for ー
        ("ッー", "cl cl"),
        ("クァ", "k u a"),  # not in OpenJTalk's table -> single characters
    ],
)
def test_kana_to_phonemes(kana: str, expected: str) -> None:
    assert ph.kana_to_phonemes(kana) == expected.split()


def test_kana_extended_table() -> None:
    assert ph.kana_to_phonemes("クァルテット", extended=True) == sp("kw a r u t e cl t o")
    assert ph.kana_to_phonemes("フュージョン", extended=True) == sp("fy u u j o N")
    assert ph.kana_to_phonemes("ぢゃ", extended=True) == ["j", "a"]
    assert ph.kana_to_phonemes("ヵ", extended=True) == ["k", "a"]


@pytest.mark.parametrize(
    ("kana", "expected"),
    [
        # Kana that OpenJTalk's table lacks but Mecari keeps in prons
        # ("ヷヸヹヺヵ" -> pron "ヷヸヹヺか"); in the default table too.
        ("ヵ", "k a"),
        ("ゕ", "k a"),  # hiragana ゕ = katakana ヵ
        ("ヷ", "v a"),
        ("ヸ", "v i"),
        ("ヹ", "v e"),
        ("ヺ", "v o"),
        ("ヷヸヹヺか", "v a v i v e v o k a"),
    ],
)
def test_kana_outside_openjtalk_table(kana: str, expected: str) -> None:
    assert ph.kana_to_phonemes(kana) == expected.split()
    assert ph.kana_to_phonemes(kana, extended=True) == expected.split()


def test_every_kana_is_covered() -> None:
    # Every kana Mecari counts as a mora (ぁ U+3041 .. ゖ U+3096, ァ U+30A1 ..
    # ヺ U+30FA) produces phonemes with the default table.
    kana = [chr(c) for c in (*range(0x3041, 0x3097), *range(0x30A1, 0x30FB))]
    missing = [k for k in kana if not ph.kana_to_phonemes(k)]
    assert missing == []


def test_hiragana_equals_katakana() -> None:
    for c in range(0x3041, 0x3097):
        h = chr(c)
        assert ph.kana_to_phonemes(h) == ph.kana_to_phonemes(chr(c + 0x60)), h


def test_kana_punctuation_and_other_chars() -> None:
    assert ph.kana_to_phonemes("、あ。。い？") == ["a", "pau", "i"]
    assert ph.kana_to_phonemes("あABCい") == ["a", "i"]
    assert ph.kana_to_phonemes("") == []
    assert ph.kana_to_phonemes("ー") == []


def test_split_moras_matches_mecari() -> None:
    assert ph.split_moras("きゃっきゃ") == ["きゃ", "っ", "きゃ"]
    assert ph.split_moras("ティーカップ") == ["ティ", "ー", "カ", "ッ", "プ"]
    # No yoon after ン / ッ / ー / another small kana.
    assert ph.split_moras("ンャッャーャァィ") == ["ン", "ャ", "ッ", "ャ", "ー", "ャ", "ァ", "ィ"]
    assert ph.split_moras("aかb") == ["か"]
    assert ph.split_moras("aかb", keep_non_kana=True) == ["a", "か", "b"]


# --------------------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        ("s a N p o", "s a N_m p o"),
        ("k o N n i", "k o N_n n i"),
        ("g e N k i", "g e N_ng k i"),
        ("h o N", "h o N_uvular"),
        ("h o N a", "h o N_uvular a"),
        ("h o N s a", "h o N_uvular s a"),
        ("s a [ N ] p o", "s a [ N_m ] p o"),  # prosody symbols are skipped
        ("s a N _ p o", "s a N_m _ p o"),  # piper-plus skips "_"
        ("s a N pau p o", "s a N_uvular pau p o"),  # ... but not "pau"
        ("N N p", "N_uvular N_m p"),
    ],
)
def test_apply_n_variants(tokens: str, expected: str) -> None:
    assert ph.apply_n_variants(tokens.split()) == expected.split()


def test_devoice_vowels() -> None:
    assert ph.devoice_vowels(sp("d e s u")) == sp("d e s U")
    assert ph.devoice_vowels(sp("d e s u $")) == sp("d e s U $")
    assert ph.devoice_vowels(sp("d e s u ?")) == sp("d e s u ?")
    assert ph.devoice_vowels(sp("s u k i")) == sp("s U k i")
    assert ph.devoice_vowels(sp("k i cl t o")) == sp("k I cl t o")
    # Never two devoiced vowels in a row.
    assert ph.devoice_vowels(sp("k i k u ch i")) == sp("k I k u ch I")
    # Voiced neighbours block devoicing; symbols are transparent.
    assert ph.devoice_vowels(sp("g i k u")) == sp("g i k U")
    assert ph.devoice_vowels(sp("m a ] s u")) == sp("m a ] s U")
    assert ph.devoice_vowels(sp("s u ] k a")) == sp("s U ] k a")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("行きます", "$"),
        ("行きます。", "$"),
        ("行く？", "?"),
        ("行く?", "?"),
        ("行く！？", "?!"),
        ("行く？！", "?!"),
        ("行く?!", "?!"),
        ("行く。？", "?."),
        ("行く～？", "?~"),
        ("行く？ ", "?"),
    ],
)
def test_question_marker(text: str, expected: str) -> None:
    assert ph.question_marker(text) == expected


# --------------------------------------------------------------------------- results


def test_to_phonemes_tokyo() -> None:
    # pyopenjtalk.g2p: "t o o ky o o e i k i m a s U"
    assert ph.to_phonemes(TOKYO) == sp("t o o ky o o e i k i m a s u")
    assert ph.to_phonemes(TOKYO, devoice=True) == sp("t o o ky o o e i k i m a s U")


def test_to_phonemes_pauses_and_specials() -> None:
    r = res(
        "、あ。。*い∅う。",
        sil(),
        start("あ"),
        sil("sil-m"),
        sil("sil-l"),
        Part("*", is_special=True, has_accent=False, accent_type=None),
        start("い"),
        Part("∅", is_special=True, has_accent=False, accent_type=None),
        cont("う"),
        sil(),
    )
    assert ph.to_phonemes(r) == ["a", "pau", "i", "u"]


def test_to_phonemes_without_pitch_accent() -> None:
    r = res(
        "東京",
        Part("とーきょー", has_accent=False, accent_type=None),
        Part("え", has_accent=False, accent_type=None),
        pitch=False,
    )
    assert ph.to_phonemes(r) == sp("t o o ky o o e")
    with pytest.raises(ValueError, match="pitch"):
        ph.to_prosody_symbols(r)
    with pytest.raises(ValueError, match="pitch"):
        ph.mora_prosody(r)


def test_to_phonemes_long_vowel_across_parts_and_after_pause() -> None:
    r = res("x", start("か"), cont("ー"), sil(), start("ーい"))
    assert ph.to_phonemes(r) == ["k", "a", "a", "pau", "i"]


def test_to_phonemes_n_variants() -> None:
    r = res("散歩", start("さんぽ"))
    assert ph.to_phonemes(r, n_variants=True) == sp("s a N_m p o")
    assert ph.to_phonemes(r) == sp("s a N p o")


def test_mora_prosody_matches_openjtalk_a_fields() -> None:
    moras = ph.mora_prosody(TOKYO)
    got = [(m.mora, m.a1, m.a2, m.a3) for m in moras]
    # Values of pyopenjtalk's /A: fields for the same sentence.
    assert got == [
        ("ト", -4, 1, 5),
        ("ー", -3, 2, 4),
        ("キョ", -2, 3, 3),
        ("ー", -1, 4, 2),
        ("エ", 0, 5, 1),
        ("イ", -2, 1, 4),
        ("キ", -1, 2, 3),
        ("マ", 0, 3, 2),
        ("ス", 1, 4, 1),
    ]
    assert [m.phrase_index for m in moras] == [0] * 5 + [1] * 4
    assert [m.accent_type for m in moras] == [0] * 5 + [3] * 4
    assert [m.high for m in moras] == [False, True, True, True, True, False, True, True, False]
    assert moras[2].phonemes == ("ky", "o")
    assert moras[3].phonemes == ("o",)


def test_mora_prosody_pause_flags() -> None:
    moras = ph.mora_prosody(KYOU)
    flagged = [m.mora for m in moras if m.pause_before]
    assert flagged == ["サ"]
    assert moras[0].high  # atamadaka: first mora high


def test_to_prosody_symbols_tokyo_matches_pyopenjtalk() -> None:
    # pyopenjtalk + piper-plus: ^ t o [ o ky o o e i [ k i m a ] s U $
    expected = sp("^ t o [ o ky o o e i [ k i m a ] s U $")
    assert ph.to_prosody_symbols(TOKYO, devoice=True) == expected
    assert ph.to_prosody_symbols(TOKYO) == [t if t != "U" else "u" for t in expected]


def test_to_prosody_symbols_question_matches_pyopenjtalk() -> None:
    # pyopenjtalk + piper-plus (before N variants):
    # ky o ] [ o w a i [ i t e ] [ N k i d e s U n e _ s a [ N p o sh i m a sh o ] o k a
    expected = sp(
        "^ ky o ] [ o w a i [ i t e ] [ N_ng k i d e s u n e _ "
        "s a [ N_m p o sh i m a sh o ] o k a ?"
    )
    assert ph.to_prosody_symbols(KYOU) == expected


def test_to_prosody_symbols_piper_plus_hash_rule() -> None:
    # piper-plus emits "#" only when a2 == a3 and the next label starts a
    # phrase, i.e. around one-mora phrases (and after each of their phonemes).
    # pyopenjtalk + piper-plus for その目: "s o [ n o m # e"
    r = res("その目", start("その"), start("め", 1))
    assert ph.to_prosody_symbols(r) == sp("^ s o [ n o m # e $")
    r = res("木と花", start("き", 1), start("と"), start("はな"))
    assert ph.to_prosody_symbols(r) == sp("^ k # i # t # o # h a [ n a $")
    # ESPnet's rule puts "#" after the last phoneme of every phrase instead.
    assert ph.to_prosody_symbols(r, style="espnet") == sp("^ k i # t o # h a [ n a $")


def test_to_prosody_symbols_espnet_style() -> None:
    assert ph.to_prosody_symbols(TOKYO, style="espnet") == (
        sp("^ t o [ o ky o o e # i [ k i m a ] s u $")
    )
    # Atamadaka: ESPnet's elif chain emits only "]" after the first mora.
    assert ph.to_prosody_symbols(KYOU, style="espnet", n_variants=False)[:5] == [
        "^",
        "ky",
        "o",
        "]",
        "o",
    ]
    with pytest.raises(ValueError, match="style"):
        ph.to_prosody_symbols(TOKYO, style="other")


def test_yoon_attaches_to_previous_part() -> None:
    # A part starting with a small kana joins the previous mora (Mecari's
    # AppendAsMoras); its local mora 1 is that joined mora.
    r = res("x", start("き"), cont("ゃく", 1))
    moras = ph.mora_prosody(r)
    assert [m.mora for m in moras] == ["キャ", "ク"]
    assert moras[0].accent_type == 1
    assert ph.to_phonemes(r) == sp("ky a k u")
    # phrase_start on such a part cannot split the joined mora.
    r2 = res("x", start("き"), start("ゃく"))
    assert {m.phrase_index for m in ph.mora_prosody(r2)} == {0}
    # After ん a small kana stays a separate mora and may start a phrase.
    r3 = res("x", start("ん"), start("ゃ"))
    assert [m.phrase_index for m in ph.mora_prosody(r3)] == [0, 1]


def test_accent_edge_cases() -> None:
    # Only the first nucleus in a phrase is used; out-of-range types are ignored.
    r = res("x", start("あい", 1), cont("うえ", 2))
    assert {m.accent_type for m in ph.mora_prosody(r)} == {1}
    r = res("x", start("あい", 5))
    assert {m.accent_type for m in ph.mora_prosody(r)} == {0}
    # Parts without accent (e.g. too long for the accent model) continue the phrase.
    r = res("x", start("あ"), Part("い", has_accent=False, accent_type=None))
    assert [m.phrase_index for m in ph.mora_prosody(r)] == [0, 0]
    # Empty result.
    empty = res("")
    assert ph.to_phonemes(empty) == []
    assert ph.to_prosody_symbols(empty) == ["^", "$"]


def test_katakana_prons_are_accepted() -> None:
    r = res("東京へ行きます", start("トーキョー"), cont("エ"), start("イキ"), cont("マス", 1))
    assert ph.to_prosody_symbols(r) == ph.to_prosody_symbols(TOKYO)


def test_part_relative_accent_type_example() -> None:
    # 行きました: いき (^, 0) + まし (1) + た (0) -> phrase nucleus 3 (ま).
    r = res("行きました", start("いき"), cont("まし", 1), cont("た"))
    moras = ph.mora_prosody(r)
    assert {m.accent_type for m in moras} == {3}
    assert ph.to_prosody_symbols(r) == sp("^ i [ k i m a ] sh i t a $")


# --------------------------------------------------------------------------- accent information


def unknown(pron: str) -> Part:
    """A regular part without accent information (e.g. over the accent limit)."""
    return Part(pron, has_accent=False, accent_type=None)


def test_phrase_without_accent_information_is_unknown() -> None:
    # No part of the phrase has accent information (upstream: a word longer
    # than the accent limit): unknown, not heiban, and no "[" / "]".
    r = res("x", unknown("あいう"))
    moras = ph.mora_prosody(r)
    assert [m.accent_type for m in moras] == [None, None, None]
    assert [m.high for m in moras] == [None, None, None]
    # A1 uses the heiban formula as a placeholder; A2/A3 as usual.
    assert [(m.a1, m.a2, m.a3) for m in moras] == [(-2, 1, 3), (-1, 2, 2), (0, 3, 1)]
    assert ph.to_prosody_symbols(r) == sp("^ a i u $")
    assert ph.to_prosody_symbols(r, style="espnet") == sp("^ a i u $")
    # Known phrases around it keep their marks; "#" / "_" boundaries stay.
    r = res("x", start("はな"), sil(), unknown("あいう"), sil(), start("はな", 1))
    assert ph.to_prosody_symbols(r) == sp("^ h a [ n a _ a i u _ h a ] [ n a $")
    r = res("x", unknown("か"), start("はな"))
    assert ph.to_prosody_symbols(r) == sp("^ k # a # h a [ n a $")
    assert ph.to_prosody_symbols(r, style="espnet") == sp("^ k a # h a [ n a $")


def test_unknown_part_before_nucleus_makes_phrase_unknown() -> None:
    # これは<long word>です: one phrase; the unknown part could hold the fall.
    r = res("x", start("これ"), cont("わ"), unknown("あんち"), cont("です"))
    moras = ph.mora_prosody(r)
    assert {m.phrase_index for m in moras} == {0}
    assert {m.accent_type for m in moras} == {None}
    assert {m.high for m in moras} == {None}
    assert ph.to_prosody_symbols(r) == sp("^ k o r e w a a N_n ch i d e s u $")
    # A nucleus found only after the unknown part is not used.
    r = res("x", start("これ"), unknown("あんち"), cont("です", 1))
    assert {m.accent_type for m in ph.mora_prosody(r)} == {None}
    assert "]" not in ph.to_prosody_symbols(r)
    # A nucleus found before the unknown part is kept.
    r = res("x", start("これ", 1), unknown("あんち"), cont("です"))
    moras = ph.mora_prosody(r)
    assert {m.accent_type for m in moras} == {1}
    assert moras[0].high is True
    assert ph.to_prosody_symbols(r) == sp("^ k o ] [ r e a N_n ch i d e s u $")


def test_unknown_part_without_kana_does_not_hide_the_accent() -> None:
    # A part with no kana mora has no pitch to hide (and adds no mora).
    r = res("x", start("これ"), unknown("abc"), cont("です", 1))
    assert {m.accent_type for m in ph.mora_prosody(r)} == {3}


def test_kana_outside_openjtalk_table_in_prosody() -> None:
    # Real prons_pitch output for "ヷヸヹヺヵ": one part "ヷヸヹヺか", nucleus 3.
    r = res("ヷヸヹヺヵ", start("ヷヸヹヺか", 3))
    assert ph.to_phonemes(r) == sp("v a v i v e v o k a")
    assert ph.to_prosody_symbols(r) == sp("^ v a [ v i v e ] v o k a $")


def test_ipa_inventory_and_explicit_quality_limits() -> None:
    """Every emitted default phone has a broad IPA mapping.

    The renderer is deliberately strict so a future phoneme-table addition
    cannot silently produce a partial transcription.
    """
    phones = {phone for values in ph._DEFAULT_TABLE.values() for phone in values}
    phones.update({"cl", "N", "pau"})
    for phone in phones:
        assert ph.to_ipa([phone])
    assert ph.to_ipa(["t", "o", "o"], long_vowels=True) == ["t", "oː"]
    assert ph.to_ipa(["N", "p"], assimilate=True) == ["m", "p"]
    with pytest.raises(ValueError, match="unknown phone"):
        ph.to_ipa(["not-a-phone"])


def test_marks_of_phoneme_less_mora_are_kept() -> None:
    # "ー" at the start of the utterance has no phonemes; its marks (here the
    # nucleus "]" and the rise "[") go right after the previous token.
    r = res("x", start("ーか", 1))
    assert ph.to_prosody_symbols(r) == sp("^ ] [ k a $")
    assert ph.to_prosody_symbols(r, style="espnet") == sp("^ ] k a $")
    # Right after a pause: placed after "_".
    r = res("x", start("か"), sil(), start("ーい", 1))
    assert ph.to_prosody_symbols(r) == sp("^ k # a _ ] [ i $")
    r = res("x", start("か"), sil(), start("ーい"))
    assert ph.to_prosody_symbols(r) == sp("^ k # a _ [ i $")
    # The phonemes themselves are unchanged (nothing for that "ー").
    assert ph.to_phonemes(r) == sp("k a pau i")
