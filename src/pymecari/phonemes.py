"""Kana -> phoneme conversion and piper-plus style prosody symbols.

This module turns Mecari analysis results into OpenJTalk-like phoneme
sequences, and into the prosody-annotated symbol sequences used by
`piper-plus <https://github.com/ayutaz/piper-plus>`_ ("Kurihara method":
``^``, ``$``/``?``, ``_``, ``#``, ``[``, ``]``).

Scope and limitations
---------------------
* Only the phoneme *inventory* and the kana -> phoneme table follow OpenJTalk
  (``jpcommon_rule_utf_8.h``).  This is **not** a reimplementation of
  OpenJTalk's full-context labels.  Mecari and OpenJTalk segment words,
  pronounce them and place accent phrases differently, so outputs will differ
  from ``pyopenjtalk`` for many sentences.
* Mecari predicts pronunciations, accent phrase starts and down-pitch moras.
  It does not predict vowel devoicing, part-of-speech context, breath groups
  or pause lengths, and this module does not invent them.  Vowel devoicing is
  available only as an explicit, rule-based heuristic (:func:`devoice_vowels`,
  off by default).
* Use a ``prons`` model (``prons`` / ``prons_pitch``).  ``readings`` models
  output orthographic readings (``とうきょう``, particle ``は``) instead of
  pronunciations (``とーきょー``, ``わ``).

Accent semantics (Mecari)
-------------------------
``PronPart.accent_type`` is the down-pitch mora index *within that pron part*
(1-based; 0 = no fall inside this part).  A part with ``phrase_start`` begins a
new accent phrase.  The phrase-level nucleus (OpenJTalk's accent type) is the
number of moras of the phrase before the part plus the part's ``accent_type``.
See ``docs/PIPER_PLUS.md`` for the upstream references.

Only the standard library is used.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

__all__ = [
    "PROSODY_SYMBOLS",
    "MoraProsody",
    "apply_n_variants",
    "devoice_vowels",
    "kana_to_phonemes",
    "mora_prosody",
    "question_marker",
    "split_moras",
    "to_ipa",
    "to_phonemes",
    "to_prosody_symbols",
]

# Re-export the pure IPA renderer here so callers can keep all phone-format
# helpers under ``pymecari.phonemes``.  The implementation itself is separate
# to avoid importing analysis code when only a phone list is being rendered.
from .ipa import to_ipa

# --------------------------------------------------------------------------
# Duck-typed views of pymecari.types (no import, so this module stays usable
# on its own and in tests with hand-made objects).
# --------------------------------------------------------------------------


class _PronPartLike(Protocol):
    @property
    def pron(self) -> str: ...
    @property
    def is_special(self) -> bool: ...
    @property
    def has_accent(self) -> bool: ...
    @property
    def phrase_start(self) -> bool: ...
    @property
    def accent_type(self) -> int | None: ...


class _TokenLike(Protocol):
    @property
    def pron_parts(self) -> Sequence[_PronPartLike]: ...


class _ResultLike(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def tokens(self) -> Sequence[_TokenLike]: ...
    @property
    def has_pitch_accent(self) -> bool: ...


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------

#: OpenJTalk ``jpcommon_mora_list`` (open_jtalk 1.11, jpcommon_rule_utf_8.h).
_OJT_MORA_TABLE: dict[str, tuple[str, ...]] = {
    # ア行
    "ア": ("a",), "イ": ("i",), "ウ": ("u",), "エ": ("e",), "オ": ("o",),
    "ァ": ("a",), "ィ": ("i",), "ゥ": ("u",), "ェ": ("e",), "ォ": ("o",),
    "イェ": ("y", "e"), "ウィ": ("w", "i"), "ウェ": ("w", "e"), "ウォ": ("w", "o"),
    # カ行
    "カ": ("k", "a"), "キ": ("k", "i"), "ク": ("k", "u"), "ケ": ("k", "e"), "コ": ("k", "o"),
    "ヶ": ("k", "e"),
    "キャ": ("ky", "a"), "キュ": ("ky", "u"), "キェ": ("ky", "e"), "キョ": ("ky", "o"),
    "クヮ": ("kw", "a"),
    "ガ": ("g", "a"), "ギ": ("g", "i"), "グ": ("g", "u"), "ゲ": ("g", "e"), "ゴ": ("g", "o"),
    "ギャ": ("gy", "a"), "ギュ": ("gy", "u"), "ギェ": ("gy", "e"), "ギョ": ("gy", "o"),
    "グヮ": ("gw", "a"),
    # サ行
    "サ": ("s", "a"), "シ": ("sh", "i"), "ス": ("s", "u"), "セ": ("s", "e"), "ソ": ("s", "o"),
    "スィ": ("s", "i"),
    "シャ": ("sh", "a"), "シュ": ("sh", "u"), "シェ": ("sh", "e"), "ショ": ("sh", "o"),
    "ザ": ("z", "a"), "ジ": ("j", "i"), "ズ": ("z", "u"), "ゼ": ("z", "e"), "ゾ": ("z", "o"),
    "ズィ": ("z", "i"),
    "ジャ": ("j", "a"), "ジュ": ("j", "u"), "ジェ": ("j", "e"), "ジョ": ("j", "o"),
    # タ行
    "タ": ("t", "a"), "チ": ("ch", "i"), "ツ": ("ts", "u"), "テ": ("t", "e"), "ト": ("t", "o"),
    "チャ": ("ch", "a"), "チュ": ("ch", "u"), "チェ": ("ch", "e"), "チョ": ("ch", "o"),
    "ツァ": ("ts", "a"), "ツィ": ("ts", "i"), "ツェ": ("ts", "e"), "ツォ": ("ts", "o"),
    "ティ": ("t", "i"), "トゥ": ("t", "u"),
    "テャ": ("ty", "a"), "テュ": ("ty", "u"), "テョ": ("ty", "o"),
    "ダ": ("d", "a"), "ヂ": ("j", "i"), "ヅ": ("z", "u"), "デ": ("d", "e"), "ド": ("d", "o"),
    "ディ": ("d", "i"), "ドゥ": ("d", "u"),
    "デャ": ("dy", "a"), "デュ": ("dy", "u"), "デョ": ("dy", "o"),
    "ッ": ("cl",),
    # ナ行
    "ナ": ("n", "a"), "ニ": ("n", "i"), "ヌ": ("n", "u"), "ネ": ("n", "e"), "ノ": ("n", "o"),
    "ニャ": ("ny", "a"), "ニュ": ("ny", "u"), "ニェ": ("ny", "e"), "ニョ": ("ny", "o"),
    # ハ行
    "ハ": ("h", "a"), "ヒ": ("h", "i"), "フ": ("f", "u"), "ヘ": ("h", "e"), "ホ": ("h", "o"),
    "ヒャ": ("hy", "a"), "ヒュ": ("hy", "u"), "ヒェ": ("hy", "e"), "ヒョ": ("hy", "o"),
    "ファ": ("f", "a"), "フィ": ("f", "i"), "フェ": ("f", "e"), "フォ": ("f", "o"),
    "バ": ("b", "a"), "ビ": ("b", "i"), "ブ": ("b", "u"), "ベ": ("b", "e"), "ボ": ("b", "o"),
    "ビャ": ("by", "a"), "ビュ": ("by", "u"), "ビェ": ("by", "e"), "ビョ": ("by", "o"),
    "パ": ("p", "a"), "ピ": ("p", "i"), "プ": ("p", "u"), "ペ": ("p", "e"), "ポ": ("p", "o"),
    "ピャ": ("py", "a"), "ピュ": ("py", "u"), "ピェ": ("py", "e"), "ピョ": ("py", "o"),
    # マ行
    "マ": ("m", "a"), "ミ": ("m", "i"), "ム": ("m", "u"), "メ": ("m", "e"), "モ": ("m", "o"),
    "ミャ": ("my", "a"), "ミュ": ("my", "u"), "ミェ": ("my", "e"), "ミョ": ("my", "o"),
    # ヤ行
    "ヤ": ("y", "a"), "ユ": ("y", "u"), "ヨ": ("y", "o"),
    "ャ": ("y", "a"), "ュ": ("y", "u"), "ョ": ("y", "o"),
    # ラ行
    "ラ": ("r", "a"), "リ": ("r", "i"), "ル": ("r", "u"), "レ": ("r", "e"), "ロ": ("r", "o"),
    "リャ": ("ry", "a"), "リュ": ("ry", "u"), "リェ": ("ry", "e"), "リョ": ("ry", "o"),
    # ワ行
    "ワ": ("w", "a"), "ヮ": ("w", "a"), "ヰ": ("i",), "ヱ": ("e",), "ヲ": ("o",),
    "ン": ("N",),
    # ヴ
    "ヴ": ("v", "u"), "ヴァ": ("v", "a"), "ヴィ": ("v", "i"), "ヴェ": ("v", "e"),
    "ヴォ": ("v", "o"),
    "ヴャ": ("by", "a"), "ヴュ": ("by", "u"), "ヴョ": ("by", "o"),
}  # fmt: skip

#: Kana that OpenJTalk's table does not define but Mecari keeps in its prons
#: (``ヷヸヹヺヵ`` -> pron ``ヷヸヹヺか``).  Always enabled, so that every kana
#: Mecari counts as a mora (ぁ-ゖ, ァ-ヺ) has phonemes; hiragana ``ゕ`` maps to
#: ``ヵ``.  OpenJTalk itself produces nothing for these kana on their own.
_KANA_ADDITIONS: dict[str, tuple[str, ...]] = {
    "ヵ": ("k", "a"),
    "ヷ": ("v", "a"), "ヸ": ("v", "i"), "ヹ": ("v", "e"), "ヺ": ("v", "o"),
}  # fmt: skip

#: Additions of the pyopenjtalk-plus OpenJTalk fork (tsukumijima/open_jtalk).
#: Enabled with ``extended=True``.  Note that ``fy`` is not in piper-plus'
#: Japanese phoneme list.
_EXTENDED_MORA_TABLE: dict[str, tuple[str, ...]] = {
    "クァ": ("kw", "a"), "クィ": ("kw", "i"), "クゥ": ("kw", "u"), "クェ": ("kw", "e"),
    "クォ": ("kw", "o"),
    "グァ": ("gw", "a"), "グィ": ("gw", "i"), "グゥ": ("gw", "u"), "グェ": ("gw", "e"),
    "グォ": ("gw", "o"),
    "デェ": ("dy", "e"), "シィ": ("s", "i"), "フュ": ("fy", "u"),
    "ヂャ": ("j", "a"), "ヂュ": ("j", "u"), "ヂョ": ("j", "o"),
}  # fmt: skip

_DEFAULT_TABLE: dict[str, tuple[str, ...]] = {**_OJT_MORA_TABLE, **_KANA_ADDITIONS}
_EXTENDED_TABLE: dict[str, tuple[str, ...]] = {**_DEFAULT_TABLE, **_EXTENDED_MORA_TABLE}

#: Symbols inserted by :func:`to_prosody_symbols` (same set as piper-plus).
PROSODY_SYMBOLS: frozenset[str] = frozenset(("^", "$", "?", "?!", "?.", "?~", "_", "#", "[", "]"))

_LONG_VOWEL = "ー"
_PAUSE = "pau"
#: Characters treated as a pause by :func:`kana_to_phonemes`.
_PAUSE_CHARS = frozenset("、。，．,.！？!?；;：:…‥")
#: Tokens skipped when looking for the phoneme following ``N`` (piper-plus).
_N_SKIP = PROSODY_SYMBOLS
_N_BILABIAL = frozenset(("m", "my", "b", "by", "p", "py"))
_N_ALVEOLAR = frozenset(("n", "ny", "t", "ty", "d", "dy", "ts", "ch"))
_N_VELAR = frozenset(("k", "ky", "kw", "g", "gy", "gw"))

_VOICELESS_ONSETS = frozenset(
    ("k", "ky", "kw", "s", "sh", "t", "ty", "ch", "ts", "h", "hy", "f", "fy", "p", "py")
)
_VOWELS = frozenset("aiueoAIUEO")

# --------------------------------------------------------------------------
# Mora splitting (port of mecari/japanese_moras.cc)
# --------------------------------------------------------------------------

_YOON = frozenset("ぁぃぅぇぉゎゃゅょァィゥェォヮャュョ")
_NO_YOON_AFTER = _YOON | frozenset("ーッンっん")


_HIRAGANA_FIRST, _HIRAGANA_LAST = 0x3041, 0x3096  # ぁ .. ゖ
_KATAKANA_FIRST, _KATAKANA_LAST = 0x30A1, 0x30FA  # ァ .. ヺ
_HIRA_TO_KATA = 0x60


def _is_kana(ch: str) -> bool:
    o = ord(ch)
    return (
        _HIRAGANA_FIRST <= o <= _HIRAGANA_LAST
        or _KATAKANA_FIRST <= o <= _KATAKANA_LAST
        or ch == _LONG_VOWEL
    )


def _to_katakana(text: str) -> str:
    return "".join(
        chr(ord(c) + _HIRA_TO_KATA) if _HIRAGANA_FIRST <= ord(c) <= _HIRAGANA_LAST else c
        for c in text
    )


def split_moras(pron: str, *, keep_non_kana: bool = False) -> list[str]:
    """Splits kana into moras the same way as Mecari's ``MoraIterator``.

    A kana followed by a small kana (ゃ, ィ, ...) forms one mora unless the
    first one is itself small, ``ー``, ``ッ`` or ``ン``.  Non-kana characters are
    dropped unless ``keep_non_kana`` is true (then each one is yielded alone).
    """
    out: list[str] = []
    i, n = 0, len(pron)
    while i < n:
        ch = pron[i]
        if _is_kana(ch):
            if ch not in _NO_YOON_AFTER and i + 1 < n and pron[i + 1] in _YOON:
                out.append(pron[i : i + 2])
                i += 2
            else:
                out.append(ch)
                i += 1
        else:
            if keep_non_kana:
                out.append(ch)
            i += 1
    return out


def _mora_to_phonemes(
    mora: str, prev: str | None, table: dict[str, tuple[str, ...]]
) -> tuple[str, ...]:
    """Phonemes of one katakana mora; ``prev`` is the previous phoneme."""
    if mora == _LONG_VOWEL:
        # OpenJTalk repeats the previous phoneme (even N / cl).
        return (prev,) if prev is not None and prev != _PAUSE else ()
    hit = table.get(mora)
    if hit is not None:
        return hit
    # Unknown combination: OpenJTalk falls back to the single characters.
    out: list[str] = []
    for ch in mora:
        out.extend(table.get(ch, ()))
    return tuple(out)


def kana_to_phonemes(kana: str, *, extended: bool = False) -> list[str]:
    """Converts katakana or hiragana to an OpenJTalk-style phoneme list.

    * Uses OpenJTalk's kana table (``a i u e o N cl k ky ... v``) plus the kana
      it lacks (ヵ/ゕ -> ``k a``, ヷ ヸ ヹ ヺ -> ``v a`` ``v i`` ``v e`` ``v o``);
      with ``extended=True`` also the additions of pyopenjtalk-plus (``kw a``
      for クァ, ``fy u`` for フュ, ...).
    * ``ー`` repeats the previous phoneme (``トーキョー`` -> ``t o o ky o o``),
      as OpenJTalk does.  ``ッ`` -> ``cl``, ``ン`` -> ``N``.
    * Punctuation (、。！？ etc.) becomes ``pau`` between phonemes; leading,
      trailing and repeated pauses are dropped.  Other characters are ignored.
    * Vowels are never devoiced here (see :func:`devoice_vowels`).

    >>> kana_to_phonemes("とーきょー")
    ['t', 'o', 'o', 'ky', 'o', 'o']
    """
    table = _EXTENDED_TABLE if extended else _DEFAULT_TABLE
    out: list[str] = []
    pending_pause = False
    for mora in split_moras(_to_katakana(kana), keep_non_kana=True):
        if not _is_kana(mora[0]):
            if mora in _PAUSE_CHARS and out:
                pending_pause = True
            continue
        phs = _mora_to_phonemes(mora, out[-1] if out else None, table)
        if not phs:
            continue
        if pending_pause:
            out.append(_PAUSE)
            pending_pause = False
        out.extend(phs)
    return out


# --------------------------------------------------------------------------
# Post-processing helpers
# --------------------------------------------------------------------------


def apply_n_variants(tokens: Sequence[str]) -> list[str]:
    """Replaces ``N`` with piper-plus' context-dependent variants.

    ``N_m`` before m/my/b/by/p/py, ``N_n`` before n/ny/t/ty/d/dy/ts/ch,
    ``N_ng`` before k/ky/kw/g/gy/gw, ``N_uvular`` otherwise (vowels, other
    consonants, end).  Prosody symbols (``_ # [ ] ^ $ ?``) are skipped when
    looking for the next phoneme; ``pau`` is not skipped (as in piper-plus'
    non-prosody mode).
    """
    out = list(tokens)
    nxt: str | None = None
    for i in range(len(out) - 1, -1, -1):
        tok = out[i]
        if tok == "N":
            if nxt is None:
                out[i] = "N_uvular"
            elif nxt in _N_BILABIAL:
                out[i] = "N_m"
            elif nxt in _N_ALVEOLAR:
                out[i] = "N_n"
            elif nxt in _N_VELAR:
                out[i] = "N_ng"
            else:
                out[i] = "N_uvular"
            nxt = out[i]
        elif tok not in _N_SKIP:
            nxt = tok
    return out


def devoice_vowels(tokens: Sequence[str]) -> list[str]:
    """Marks likely devoiced vowels with OpenJTalk's uppercase (``I``, ``U``).

    **Heuristic, off by default everywhere.**  Mecari does not predict vowel
    devoicing; this is a simple rule, not OpenJTalk's rule set:

    * only ``i`` / ``u``;
    * preceded by a voiceless consonant (k ky kw s sh t ty ch ts h hy f fy p py);
    * followed by a voiceless consonant or ``cl``, or by the end of the
      utterance / a pause (``pau``, ``_``, ``$``) -- but not before ``?``;
    * never two devoiced vowels in a row.

    Prosody symbols ``[ ] #`` and ``^`` are ignored when looking at neighbours.
    """
    out = list(tokens)
    transparent = {"[", "]", "#", "^"}

    def neighbour(start: int, step: int) -> str | None:
        j = start + step
        while 0 <= j < len(out):
            if out[j] not in transparent:
                return out[j]
            j += step
        return None

    last_devoiced_at: int | None = None
    prev_vowel_idx: int | None = None
    for i, tok in enumerate(out):
        if tok not in _VOWELS:
            continue
        if tok in ("i", "u"):
            prev = neighbour(i, -1)
            nxt = neighbour(i, +1)
            follows_ok = nxt is None or nxt in _VOICELESS_ONSETS or nxt in ("cl", _PAUSE, "_", "$")
            consecutive = last_devoiced_at is not None and last_devoiced_at == prev_vowel_idx
            if prev in _VOICELESS_ONSETS and follows_ok and not consecutive:
                out[i] = tok.upper()
                last_devoiced_at = i
        prev_vowel_idx = i
    return out


def question_marker(text: str) -> str:
    """End-of-sentence symbol chosen from the text ending (same as piper-plus).

    ``?!`` (?! ！？ ？！), ``?.`` (?. 。？ ？。), ``?~`` (?~ ～？ ？～),
    ``?`` (? ？), otherwise ``$``.
    """
    s = text.strip()
    if s.endswith(("?!", "！？", "？！")):
        return "?!"
    if s.endswith(("?.", "。？", "？。")):
        return "?."
    if s.endswith(("?~", "～？", "？～")):
        return "?~"
    if s.endswith(("?", "？")):
        return "?"
    return "$"


# --------------------------------------------------------------------------
# AnalysisResult -> accent phrases / moras
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MoraProsody:
    """One mora with OpenJTalk-like A1/A2/A3 accent features.

    Attributes:
        mora: The mora in katakana (as split by Mecari, e.g. ``"キョ"``).
        phonemes: Phonemes of this mora (no devoicing, ``N`` not specialised).
        phrase_index: 0-based index of the accent phrase in the result.
        a1: Position relative to the nucleus: ``a2 - accent_type``, or
            ``a2 - mora_count`` for flat (heiban) phrases and, as a
            placeholder, for phrases with unknown accent.  0 = nucleus
            (or the last mora of a flat / unknown phrase).  Not clipped to +-49.
        a2: 1-based mora position in the accent phrase (forward).
        a3: 1-based mora position in the accent phrase (backward).
        accent_type: Nucleus mora of the phrase (1-based), 0 = heiban,
            ``None`` = unknown (see below).
        mora_count: Number of moras in the phrase.
        high: Tokyo-style pitch: first mora is high only for accent 1;
            later moras are high up to the nucleus (all, for heiban).
            ``None`` when the accent of the phrase is unknown.
        pause_before: A pause (Mecari ``sil*`` / ``*`` pron) precedes this mora.

    The accent of a phrase is unknown (``accent_type is None``) when no part
    of it has accent information, or when a part without accent information
    (``has_accent`` false, e.g. a word longer than upstream's accent limit)
    comes before the nucleus was found: that part could hold the fall.  Same
    rule as :attr:`pymecari.types.AccentPhrase.accent_type`.
    """

    mora: str
    phonemes: tuple[str, ...]
    phrase_index: int
    a1: int
    a2: int
    a3: int
    accent_type: int | None
    mora_count: int
    high: bool | None
    pause_before: bool


@dataclass
class _Phrase:
    moras: list[str] = field(default_factory=list)
    accent: int = 0
    pause_before: bool = False
    #: Some part of the phrase has accent information.
    any_accent: bool = False
    #: A part with kana but without accent information came before the nucleus.
    unknown_before_nucleus: bool = False

    @property
    def accent_known(self) -> bool:
        return self.any_accent and not self.unknown_before_nucleus


def _is_pause_pron(pron: str) -> bool:
    # sil, sil-s, sil-m, sil-l; "*" (unknown) is also read as a pause by the
    # upstream TTS pipeline (japanese_allowed_accent_labels.cc).
    return pron.startswith("sil") or pron == "*"


def _is_special_pron(pron: str) -> bool:
    return pron in {"∅", "*"} or pron.startswith("sil")


def _build_phrases(result: _ResultLike) -> list[_Phrase]:
    phrases: list[_Phrase] = []
    cur: _Phrase | None = None
    pending_pause = False
    for token in result.tokens:
        for part in token.pron_parts:
            pron = part.pron
            if part.is_special or _is_special_pron(pron):
                if _is_pause_pron(pron):
                    cur = None
                    pending_pause = bool(phrases)
                continue
            local = split_moras(_to_katakana(pron))
            if not local:
                continue
            attach = (
                cur is not None
                and bool(cur.moras)
                and local[0] in _YOON
                and _is_kana(cur.moras[-1][-1])
                and cur.moras[-1][-1] not in _NO_YOON_AFTER
            )
            starts_phrase = part.has_accent and part.phrase_start and not attach
            if cur is None or starts_phrase:
                cur = _Phrase(pause_before=pending_pause)
                phrases.append(cur)
                pending_pause = False
                attach = False
            base = len(cur.moras)
            if attach:
                cur.moras[-1] += local[0]
                cur.moras.extend(local[1:])
                first_index = base  # local mora 1 -> phrase mora `base`
            else:
                cur.moras.extend(local)
                first_index = base + 1
            if not part.has_accent:
                # No accent information for these moras (e.g. a part over the
                # accent limit): the fall may be in them, so the phrase accent
                # is unknown unless the nucleus was already found.
                if cur.accent == 0:
                    cur.unknown_before_nucleus = True
                continue
            cur.any_accent = True
            accent_type = part.accent_type or 0
            if 0 < accent_type <= len(local) and cur.accent == 0 and not cur.unknown_before_nucleus:
                cur.accent = first_index + accent_type - 1
    return phrases


def _require_pitch(result: _ResultLike) -> None:
    if not getattr(result, "has_pitch_accent", False):
        raise ValueError(
            "this function needs a pitch-accent model result "
            "(e.g. model='prons_pitch'); got a result without pitch accents"
        )


def mora_prosody(result: _ResultLike, *, extended: bool = False) -> tuple[MoraProsody, ...]:
    """Per-mora accent features computed from Mecari's accent predictions.

    Accent phrases start at pron parts with ``phrase_start`` (and after
    pauses); the nucleus is the first non-zero part ``accent_type`` in the
    phrase, converted to a phrase-level mora index.  A phrase without accent
    information, or with a part without it before the nucleus, has
    ``accent_type=None`` and ``high=None`` (see :class:`MoraProsody`).  A1/A2/A3 follow the
    definitions of OpenJTalk's ``/A:`` label field but are computed from
    Mecari's predictions, so they are *not* identical to OpenJTalk's labels.

    Raises:
        ValueError: if ``result`` comes from a model without pitch accent.
    """
    _require_pitch(result)
    table = _EXTENDED_TABLE if extended else _DEFAULT_TABLE
    out: list[MoraProsody] = []
    prev: str | None = None
    for p_idx, phrase in enumerate(_build_phrases(result)):
        count = len(phrase.moras)
        known = phrase.accent_known
        acc = phrase.accent if known else 0
        for i, mora in enumerate(phrase.moras, start=1):
            phs = _mora_to_phonemes(mora, None if (i == 1 and phrase.pause_before) else prev, table)
            if phs:
                prev = phs[-1]
            high: bool | None = None
            if known:
                high = (acc == 1) if i == 1 else (acc == 0 or i <= acc)
            out.append(
                MoraProsody(
                    mora=mora,
                    phonemes=phs,
                    phrase_index=p_idx,
                    a1=i - (acc if acc else count),
                    a2=i,
                    a3=count - i + 1,
                    accent_type=acc if known else None,
                    mora_count=count,
                    high=high,
                    pause_before=phrase.pause_before and i == 1,
                )
            )
    return tuple(out)


def to_phonemes(
    result: _ResultLike,
    *,
    n_variants: bool = False,
    devoice: bool = False,
    extended: bool = False,
) -> list[str]:
    """Flat OpenJTalk-style phonemes for a Mecari result.

    Pauses predicted by Mecari (``sil*`` prons, and ``*`` = unknown, which
    the upstream TTS pipeline reads as a pause) become a single ``pau``
    between phonemes; ``∅`` prons produce nothing.  No leading / trailing
    ``sil`` is added (like ``pyopenjtalk.g2p``).  Works with any model, but
    only ``prons`` models give pronunciations (``readings`` give spellings).

    Args:
        n_variants: Replace ``N`` with ``N_m`` / ``N_n`` / ``N_ng`` /
            ``N_uvular`` (piper-plus).
        devoice: Apply the :func:`devoice_vowels` heuristic.
        extended: Use the pyopenjtalk-plus table additions.
    """
    table = _EXTENDED_TABLE if extended else _DEFAULT_TABLE
    out: list[str] = []
    for phrase in _build_phrases(result):
        if phrase.pause_before and out:
            out.append(_PAUSE)
        prev: str | None = None if phrase.pause_before else (out[-1] if out else None)
        for mora in phrase.moras:
            phs = _mora_to_phonemes(mora, prev, table)
            out.extend(phs)
            if phs:
                prev = phs[-1]
    if devoice:
        out = devoice_vowels(out)
    if n_variants:
        out = apply_n_variants(out)
    return out


def _piper_plus_marks(m: MoraProsody, a2_next: int, last_in_mora: bool) -> list[str]:
    # Exactly piper-plus' conditions (independent ifs, in this order).  No
    # pitch marks ("]" / "[") when the phrase accent is unknown.
    del last_in_mora
    a1, a2, a3, pitch = m.a1, m.a2, m.a3, m.accent_type is not None
    marks: list[str] = []
    if pitch and a1 == 0 and a2_next == a2 + 1:
        marks.append("]")
    if a2 == a3 and a2_next == 1:
        marks.append("#")
    if pitch and a2 == 1 and a2_next == a2 + 1:
        marks.append("[")
    return marks


def _espnet_marks(m: MoraProsody, a2_next: int, last_in_mora: bool) -> list[str]:
    # ESPnet pyopenjtalk_g2p_prosody (Kurihara et al. 2021): elif chain.  No
    # pitch marks ("]" / "[") when the phrase accent is unknown.
    a1, a2, a3, pitch = m.a1, m.a2, m.a3, m.accent_type is not None
    if a3 == 1 and a2_next == 1 and last_in_mora:
        return ["#"]
    if pitch and a1 == 0 and a2_next == a2 + 1:
        return ["]"]
    if pitch and a2 == 1 and a2_next == a2 + 1:
        return ["["]
    return []


def _symbols_for_mora_stream(
    moras: Iterable[MoraProsody], style: Literal["piper-plus", "espnet"]
) -> list[str]:
    marks_fn = _piper_plus_marks if style == "piper-plus" else _espnet_marks
    seq = list(moras)
    tokens: list[str] = []
    for k, m in enumerate(seq):
        if m.pause_before and tokens:
            tokens.append("_")
        has_next = k + 1 < len(seq) and not seq[k + 1].pause_before
        # -1 stands for a following pau / sil label (A:xx).
        a2_next_mora = seq[k + 1].a2 if has_next else -1
        if not m.phonemes:
            # A mora without phonemes ("ー" at the start or right after a
            # pause) still ends here: put its marks (e.g. the "]" of a nucleus
            # on it) right after the previous token instead of dropping them.
            tokens.extend(marks_fn(m, a2_next_mora, True))
            continue
        for j, ph in enumerate(m.phonemes):
            tokens.append(ph)
            # One OpenJTalk label per phoneme: the next label is the next
            # phoneme of the same mora unless this is the mora's last one.
            last = j + 1 == len(m.phonemes)
            a2_next = a2_next_mora if last else m.a2
            tokens.extend(marks_fn(m, a2_next, last))
    return tokens


def to_prosody_symbols(
    result: _ResultLike,
    *,
    n_variants: bool = True,
    devoice: bool = False,
    extended: bool = False,
    style: Literal["piper-plus", "espnet"] = "piper-plus",
) -> list[str]:
    """Phonemes with piper-plus prosody symbols, from Mecari's accents.

    Symbols: ``^`` sentence start, ``$`` end (``?``, ``?!``, ``?.``, ``?~`` for
    questions, from the text ending), ``_`` pause, ``#`` accent phrase
    boundary, ``[`` pitch rise, ``]`` pitch fall (accent nucleus).  A phrase
    whose accent is unknown (``MoraProsody.accent_type is None``) gets no
    ``[`` / ``]``, only its ``#`` / ``_`` boundaries.  The marks of a mora
    without phonemes (``ー`` at the start or after a pause) are placed right
    after the previous token.

    The symbols are derived by applying piper-plus' rules to A1/A2/A3 values
    computed by :func:`mora_prosody`, one "label" per phoneme as in
    OpenJTalk.  With ``style="piper-plus"`` (default) the conditions are
    exactly piper-plus' (``src/python_run/piper_plus/phonemize/japanese.py``),
    including its ``#`` condition ``a2 == a3 and a2_next == 1``, which in
    practice fires only around one-mora accent phrases; use this to drive
    models trained with piper-plus.  ``style="espnet"`` uses ESPnet's original
    Kurihara rule set (``#`` at every phrase end not followed by a pause).

    The result is a list of string tokens (multi-character phonemes such as
    ``"ky"`` or ``"N_m"`` are not mapped to piper-plus' PUA code points).

    Args:
        n_variants: Replace ``N`` with piper-plus' variants (default: on, as
            piper-plus always does).
        devoice: Apply the :func:`devoice_vowels` heuristic (off by default;
            piper-plus gets devoicing from OpenJTalk, Mecari does not predict it).
        extended: Use the pyopenjtalk-plus table additions.
        style: ``"piper-plus"`` or ``"espnet"`` (see above).

    Raises:
        ValueError: if ``result`` comes from a model without pitch accent.
    """
    if style not in ("piper-plus", "espnet"):
        raise ValueError(f"unknown style: {style!r}")
    body = _symbols_for_mora_stream(mora_prosody(result, extended=extended), style)
    tokens = ["^", *body, question_marker(result.text)]
    if devoice:
        tokens = devoice_vowels(tokens)
    if n_variants:
        tokens = apply_n_variants(tokens)
    return tokens
