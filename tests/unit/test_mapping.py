"""Unit tests for conservative token-to-mora/phoneme mappings."""

from __future__ import annotations

import pytest

from pymecari.mapping import AnalysisMapping, map_analysis
from pymecari.phonemes import split_moras, to_phonemes
from pymecari.types import AnalysisResult, ModelInfo, PronAlignment, PronPart, Token


def _model() -> ModelInfo:
    return ModelInfo("test", "test", None, None, "prons", False)


def _token(
    text: str,
    normalized: str,
    original_span: tuple[int, int],
    normalized_span: tuple[int, int],
    parts: tuple[PronPart, ...],
    *,
    leading_whitespace: str = "",
) -> Token:
    start, end = original_span
    norm_start, norm_end = normalized_span
    return Token(
        surface=text[start:end],
        normalized_surface=normalized[norm_start:norm_end],
        leading_whitespace=leading_whitespace,
        start=start,
        end=end,
        byte_start=len(text[:start].encode()),
        byte_end=len(text[:end].encode()),
        norm_start=norm_start,
        norm_end=norm_end,
        norm_byte_start=len(normalized[:norm_start].encode()),
        norm_byte_end=len(normalized[:norm_end].encode()),
        is_semiotic=False,
        semiotic_type=None,
        pron_parts=parts,
    )


def _part(pron: str) -> PronPart:
    return PronPart(
        pron=pron,
        moras=tuple(split_moras(pron)),
        is_special=False,
        is_foreign_script=False,
        has_accent=False,
        phrase_start=False,
        accent_type=None,
    )


def _special(pron: str = "*") -> PronPart:
    return PronPart(
        pron=pron,
        moras=(),
        is_special=True,
        is_foreign_script=False,
        has_accent=False,
        phrase_start=False,
        accent_type=None,
    )


def _result(text: str, normalized: str, *tokens: Token) -> AnalysisResult:
    return AnalysisResult(text, normalized, tuple(tokens), "", False, _model())


def test_empty_result_has_no_units_or_gaps() -> None:
    mapped = map_analysis(_result("", ""))

    assert isinstance(mapped, AnalysisMapping)
    assert mapped.tokens == ()
    assert mapped.moras == ()
    assert mapped.phonemes == ()
    assert mapped.gaps == ()


def test_moras_and_phonemes_inherit_token_spans() -> None:
    text = "東京"
    token = _token(text, text, (0, 2), (0, 2), (_part("とーきょー"),))

    mapped = map_analysis(_result(text, text, token))
    result = mapped.tokens[0]

    assert [m.value for m in result.moras] == ["と", "ー", "きょ", "ー"]
    assert [p.value for p in result.phonemes] == ["t", "o", "o", "ky", "o", "o"]
    assert all(m.granularity == "token" and not m.exact for m in result.moras)
    assert all(p.granularity == "token" and not p.exact for p in result.phonemes)
    assert all(m.original.start == 0 and m.original.end == 2 for m in result.moras)
    assert all(m.normalized.start == 0 and m.normalized.end == 2 for m in result.moras)
    assert [m.part_index for m in result.moras] == [0, 0, 0, 0]
    assert [m.mora_index for m in result.moras] == [0, 1, 2, 3]


def test_whitespace_and_nonwhitespace_gaps_are_separate() -> None:
    text = " A?B "
    normalized = " A?B "
    a = _token(text, normalized, (1, 2), (1, 2), (_part("え"),), leading_whitespace=" ")
    b = _token(text, normalized, (3, 4), (3, 4), (_part("びー"),), leading_whitespace="?")

    mapped = map_analysis(_result(text, normalized, a, b))

    assert [(g.kind, g.text) for g in mapped.gaps] == [
        ("whitespace", " "),
        ("ignored", "?"),
        ("whitespace", " "),
    ]
    assert mapped.gaps[0].original is not None
    assert mapped.gaps[0].original.start == 0
    assert mapped.gaps[1].original is not None
    assert mapped.gaps[1].original.start == 2
    assert mapped.gaps[2].original is not None
    assert mapped.gaps[2].original.start == 4


def test_special_pronunciation_is_an_ignored_gap() -> None:
    text = "😀"
    token = _token(text, text, (0, 1), (0, 1), (_special("∅"),))

    mapped = map_analysis(_result(text, text, token))

    assert mapped.tokens[0].moras == ()
    assert mapped.phonemes == ()
    ignored = [gap for gap in mapped.gaps if gap.kind == "ignored"]
    assert len(ignored) == 1
    assert ignored[0].text == text
    assert ignored[0].token_index == 0
    assert ignored[0].original is not None
    assert ignored[0].original.text == text
    assert ignored[0].original.byte_end == 4


def test_pause_pronunciation_is_distinct_from_ignored_pronunciation() -> None:
    text = "、"
    token = _token(text, text, (0, 1), (0, 1), (_special("sil-m"), _special("∅")))

    mapped = map_analysis(_result(text, text, token))

    assert [(gap.kind, gap.pron) for gap in mapped.gaps] == [
        ("pause", "sil-m"),
        ("ignored", "∅"),
    ]


def test_pause_mapping_matches_flat_pau_semantics() -> None:
    text = "あ、い"
    first = _token(text, text, (0, 1), (0, 1), (_part("あ"),))
    pause = _token(text, text, (1, 2), (1, 2), (_special("sil-m"),))
    last = _token(text, text, (2, 3), (2, 3), (_part("い"),))

    assert to_phonemes(_result(text, text, first, pause, last)) == ["a", "pau", "i"]
    mapped = map_analysis(_result(text, text, first, pause, last))
    assert [gap.kind for gap in mapped.gaps if gap.part_index is not None] == ["pause"]


def test_collapsed_normalized_spans_are_allowed_but_overlaps_are_rejected() -> None:
    text = "AB"
    normalized = ""
    first = _token(text, normalized, (0, 1), (0, 0), (_part("え"),))
    second = _token(text, normalized, (1, 2), (0, 0), (_part("びー"),))

    mapped = map_analysis(_result(text, normalized, first, second))
    assert [token.normalized.text for token in mapped.tokens] == ["", ""]

    first_original = _token(text, text, (0, 1), (0, 1), (_part("え"),))
    overlap = _token(text, text, (0, 1), (0, 1), (_part("びー"),))
    with pytest.raises(ValueError, match="original spans overlap"):
        map_analysis(_result(text, text, first_original, overlap))


def test_offsets_must_be_integer_without_float_truncation() -> None:
    token = Token(
        "A",
        "A",
        "",
        0.5,  # type: ignore[arg-type]
        1,
        0,
        1,
        0,
        1,
        0,
        1,
        False,
        None,
        (_part("え"),),
    )

    with pytest.raises(TypeError, match="start must be an integer"):
        map_analysis(_result("A", "A", token))


def test_many_short_tokens_keep_linear_coordinate_mapping() -> None:
    count = 5000
    text = "あ" * count
    parts = (_part("あ"),)
    tokens = tuple(
        Token(
            "あ",
            "あ",
            "",
            index,
            index + 1,
            index * 3,
            (index + 1) * 3,
            index,
            index + 1,
            index * 3,
            (index + 1) * 3,
            False,
            None,
            parts,
        )
        for index in range(count)
    )

    mapped = map_analysis(_result(text, text, *tokens))

    assert len(mapped.tokens) == count
    assert len(mapped.moras) == count
    assert mapped.tokens[-1].original.byte_end == count * 3


def test_original_and_normalized_spans_keep_combining_and_emoji_units() -> None:
    # The original has decomposed e + combining acute; the normalized text has
    # one precomposed character.  The mapping remains token-level and exposes
    # both coordinate systems without pretending that the mora aligns to e or
    # to the combining mark separately.
    text = "  e\u0301 😀 "
    normalized = "  é 😀 "
    first = _token(text, normalized, (2, 4), (2, 3), (_part("え"),), leading_whitespace="  ")
    emoji = _token(text, normalized, (5, 6), (4, 5), (_special(),), leading_whitespace=" ")

    mapped = map_analysis(_result(text, normalized, first, emoji))
    first_mora = mapped.tokens[0].moras[0]

    assert first_mora.original.text == "e\u0301"
    assert (first_mora.original.start, first_mora.original.end) == (2, 4)
    assert (first_mora.original.byte_start, first_mora.original.byte_end) == (2, 5)
    assert first_mora.normalized.text == "é"
    assert (first_mora.normalized.start, first_mora.normalized.end) == (2, 3)
    assert (first_mora.normalized.byte_start, first_mora.normalized.byte_end) == (2, 4)
    assert mapped.tokens[1].original.text == "😀"
    assert mapped.tokens[1].original.byte_start == 6
    assert mapped.tokens[1].original.byte_end == 10


def test_mapping_serializes_without_losing_coordinate_units() -> None:
    text = "A"
    token = _token(text, text, (0, 1), (0, 1), (_part("え"),))

    payload = map_analysis(_result(text, text, token)).to_dict()

    assert payload["tokens"][0]["moras"][0]["original"] == {
        "text": "A",
        "start": 0,
        "end": 1,
        "byte_start": 0,
        "byte_end": 1,
    }
    assert payload["tokens"][0]["phonemes"][0]["value"] == "e"


def test_invalid_span_is_rejected_instead_of_silently_mapping() -> None:
    text = "A"
    token = _token(text, text, (0, 1), (0, 1), (_part("え"),))
    invalid = Token(
        token.surface,
        "different",
        token.leading_whitespace,
        token.start,
        token.end,
        token.byte_start,
        token.byte_end,
        token.norm_start,
        token.norm_end,
        token.norm_byte_start,
        token.norm_byte_end,
        token.is_semiotic,
        token.semiotic_type,
        token.pron_parts,
    )

    with pytest.raises(ValueError, match="spans"):
        map_analysis(_result(text, text, invalid))


class _FakeAligner:
    def __init__(
        self,
        pairs: tuple[tuple[str, str], ...],
        *,
        aligned: bool = True,
        validate: bool = True,
    ) -> None:
        self.pairs = pairs
        self.aligned = aligned
        self.validate = validate

    def align(self, surface: str, pron: str, *, robust: bool = False) -> object:
        del robust
        if self.validate:
            assert "".join(s for s, _ in self.pairs) == surface
            assert "".join(p for _, p in self.pairs) == pron
        return PronAlignment(surface, pron, self.pairs, 1 if self.aligned else None)


def test_explicit_aligner_narrows_units_without_claiming_exact_mora_boundaries() -> None:
    text = "東京"
    token = _token(text, text, (0, 2), (0, 2), (_part("とーきょー"),))
    mapped = map_analysis(
        _result(text, text, token),
        aligner=_FakeAligner((("東", "とー"), ("京", "きょー"))),
    )

    assert [m.original.text for m in mapped.moras] == ["東", "東", "京", "京"]
    assert [m.granularity for m in mapped.moras] == ["aligned"] * 4
    assert all(not m.exact for m in mapped.moras)
    assert all(p.original.text == m.original.text for m in mapped.moras for p in m.phonemes)


def test_failed_explicit_alignment_retains_token_level_mapping() -> None:
    text = "東京"
    token = _token(text, text, (0, 2), (0, 2), (_part("とーきょー"),))
    mapped = map_analysis(
        _result(text, text, token),
        aligner=_FakeAligner((("東京", "とーきょー"),), aligned=False),
    )

    assert all(m.granularity == "token" for m in mapped.moras)
    assert all(m.original.text == text for m in mapped.moras)


def test_explicit_alignment_rejects_same_length_pairs_with_wrong_joined_text() -> None:
    text = "東京"
    token = _token(text, text, (0, 2), (0, 2), (_part("とーきょー"),))
    with pytest.raises(ValueError, match="does not cover"):
        map_analysis(
            _result(text, text, token),
            aligner=_FakeAligner((("東", "とー"), ("誤", "きょー")), validate=False),
        )


def test_explicit_alignment_handles_insertions_and_deletions_conservatively() -> None:
    text = "東"
    token = _token(text, text, (0, 1), (0, 1), (_part("とー"),))
    mapped = map_analysis(
        _result(text, text, token),
        aligner=_FakeAligner((("", "と"), ("東", "ー"))),
    )

    assert mapped.moras[0].granularity == "token"
    assert mapped.moras[1].granularity == "aligned"
    assert mapped.moras[1].original.text == text


def test_aligner_keeps_normalized_coordinates_coarse_when_text_differs() -> None:
    text = "東京"
    normalized = "東 京"
    token = _token(text, normalized, (0, 2), (0, 1), (_part("とーきょー"),))
    mapped = map_analysis(
        _result(text, normalized, token),
        aligner=_FakeAligner((("東", "とー"), ("京", "きょー"))),
    )

    assert mapped.moras[0].original.text == "東"
    assert mapped.moras[0].normalized.text == "東"
    assert mapped.moras[0].granularity == "aligned"


def test_accent_ranges_split_one_token_at_pron_part_boundaries() -> None:
    from dataclasses import replace

    from pymecari._convert import build_accent_phrases

    text = " 京 "
    first = replace(_part("きょ"), phrase_start=True, has_accent=True, accent_type=1)
    second = replace(_part("う"), phrase_start=True, has_accent=True, accent_type=0)
    token = _token(text, "京", (1, 2), (0, 1), (first, second))
    phrases = build_accent_phrases(text, (token,))
    r = replace(_result(text, "京", token), has_pitch_accent=True, accent_phrases=phrases)
    assert "accent_phrases" not in map_analysis(r).to_dict()
    mapped = map_analysis(r, include_accent=True)
    assert mapped.accent_phrases is not None
    a, b = mapped.accent_phrases
    assert a.original == b.original == mapped.tokens[0].original
    assert (a.original.start, a.original.byte_end, a.normalized.start) == (1, 4, 0)
    assert (a.mora_start, a.mora_end, b.mora_start, b.mora_end) == (0, 1, 1, 2)
    assert a.phoneme_end == b.phoneme_start
    assert a.phoneme_start == 0
    assert b.phoneme_end == len(mapped.phonemes)
    assert a.nucleus_mora_index == 0
    assert b.nucleus_mora_index is None
    assert b.accent_type == 0
    assert mapped.to_dict()["accent_phrases"][0]["pron"] == "きょ"


def test_accent_mapping_omits_nucleus_for_unknown_and_rejects_bad_spans() -> None:
    from dataclasses import replace

    from pymecari._convert import build_accent_phrases

    text = "彼"
    token = _token(text, text, (0, 1), (0, 1), (_part("かれ"),))
    r = _result(text, text, token)
    assert map_analysis(r, include_accent=True).to_dict()["accent_phrases"] == []
    (phrase,) = build_accent_phrases(text, (token,))
    valid = replace(r, has_pitch_accent=True, accent_phrases=(phrase,))
    mapped = map_analysis(valid, include_accent=True)
    assert mapped.accent_phrases
    assert mapped.accent_phrases[0].accent_type is None
    assert mapped.accent_phrases[0].nucleus_mora_index is None
    invalid = replace(valid, accent_phrases=(replace(phrase, end=0),))
    with pytest.raises(ValueError, match="does not match"):
        map_analysis(invalid, include_accent=True)


@pytest.mark.parametrize("special", ["∅", "*", "sil-m", "sil-s"])
def test_long_mark_across_token_boundary(special: str) -> None:
    text = "か、ー"
    first = _token(text, text, (0, 1), (0, 1), (_part("か"),))
    gap = _token(text, text, (1, 2), (1, 2), (_special(special),))
    last = _token(text, text, (2, 3), (2, 3), (_part("ー"),))
    mapped = map_analysis(_result(text, text, first, gap, last))
    assert [p.value for p in mapped.phonemes] == (["k", "a", "a"] if special == "∅" else ["k", "a"])
    adjacent = map_analysis(_result(text, text, first, last))
    assert [p.value for p in adjacent.phonemes] == ["k", "a", "a"]
