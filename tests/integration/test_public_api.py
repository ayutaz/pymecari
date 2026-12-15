"""Module-level convenience functions and the mcorpus compatibility hook."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult

TEXT = "今日はいい天気です"


def _to_katakana(s: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "\u3041" <= c <= "\u3096" else c for c in s)


@pytest.mark.model("readings")
def test_reading() -> None:
    import pymecari

    out = pymecari.reading(TEXT)
    assert isinstance(out, str)
    assert "きょう" in out


@pytest.mark.model("prons")
def test_pronunciation() -> None:
    import pymecari

    out = pymecari.pronunciation(TEXT)
    assert isinstance(out, str)
    assert "きょー" in out


@pytest.mark.model("prons_pitch")
def test_accent() -> None:
    import pymecari
    from pymecari.types import AccentPhrase

    phrases = pymecari.accent(TEXT)
    assert isinstance(phrases, list)
    assert phrases
    assert all(isinstance(p, AccentPhrase) for p in phrases)
    assert "きょー" in "".join(p.pron for p in phrases)
    for p in phrases:
        assert p.accent_type is None or 0 <= p.accent_type <= len(p.moras)


@pytest.mark.model("prons_pitch")
def test_module_functions_match_analyzer(get_analyzer: Callable[[str], Analyzer]) -> None:
    import pymecari

    analyzer = get_analyzer("prons_pitch")
    assert pymecari.accent(TEXT) == list(analyzer.analyze(TEXT).accent_phrases)
    assert analyzer.accent(TEXT) == pymecari.accent(TEXT)


@pytest.mark.model("prons_pitch")
@pytest.mark.parametrize("kana", [False, True])
def test_g2p(kana: bool) -> None:
    import pymecari

    try:
        out = pymecari.g2p(TEXT, kana=kana)
    except (ImportError, NotImplementedError) as exc:
        pytest.skip(f"pymecari.g2p is not available yet: {type(exc).__name__}: {exc}")
    assert isinstance(out, list)
    assert out
    assert all(isinstance(x, str) and x for x in out)
    if kana:
        # Katakana moras: split_moras(pron) with hiragana shifted to katakana.
        moras = pymecari.split_moras(pymecari.analyze(TEXT).pron)
        assert out == [_to_katakana(m) for m in moras]


@pytest.mark.model("prons_pitch")
def test_analyze_default_model(invariants: Callable[[AnalysisResult, str], None]) -> None:
    import pymecari

    result = pymecari.analyze(TEXT)
    invariants(result, TEXT)
    assert result.model.name == "prons_pitch"
    assert result.has_pitch_accent is True


@pytest.mark.model("readings")
def test_analyze_named_model(invariants: Callable[[AnalysisResult, str], None]) -> None:
    import pymecari

    result = pymecari.analyze(TEXT, model="readings")
    invariants(result, TEXT)
    assert result.model.name == "readings"
    assert result.has_pitch_accent is False


@pytest.mark.model("prons_pitch")
def test_analyze_model_alias() -> None:
    import pymecari

    for alias in ("mecari_prons_pitch", "mecari_prons_pitch.bin.xz"):
        assert pymecari.analyze(TEXT, model=alias).model.name == "prons_pitch"


@pytest.mark.model("prons_pitch")
@pytest.mark.parametrize(
    "text",
    ["今日はいい天気です", "㈱ＡＢＣの½は㍻ｶﾞｷﾞ", "今日は    晴れ", "", "😀"],
)
def test_normalize_matches_analysis(get_analyzer: Callable[[str], Analyzer], text: str) -> None:
    import pymecari

    out = pymecari.normalize(text)
    assert isinstance(out, str)
    assert out == get_analyzer("prons_pitch").analyze(text).normalized_text


def test_normalize_plain_text_unchanged() -> None:
    import pymecari

    assert pymecari.normalize("今日はいい天気です") == "今日はいい天気です"


@pytest.mark.parametrize(
    ("pron", "moras"),
    [
        ("キャット", ["キャ", "ッ", "ト"]),
        ("キョー", ["キョ", "ー"]),
        ("トーキョー", ["ト", "ー", "キョ", "ー"]),
        ("ア", ["ア"]),
        ("", []),
    ],
)
def test_split_and_count_moras(pron: str, moras: list[str]) -> None:
    import pymecari

    got = pymecari.split_moras(pron)
    assert list(got) == moras
    assert pymecari.count_moras(pron) == len(moras)


@pytest.mark.model("prons_pitch")
def test_moras_of_pron_parts_match_split(get_analyzer: Callable[[str], Analyzer]) -> None:
    import pymecari

    result = get_analyzer("prons_pitch").analyze("今日はいい天気です。2026年12月15日")
    for tok in result.tokens:
        for part in tok.pron_parts:
            if part.is_special:
                continue
            assert list(part.moras) == list(pymecari.split_moras(part.pron))
            assert pymecari.count_moras(part.pron) == len(part.moras)


def test_version_and_exports() -> None:
    import pymecari

    assert isinstance(pymecari.__version__, str)
    for name in (
        "Analyzer",
        "analyze",
        "reading",
        "pronunciation",
        "accent",
        "g2p",
        "normalize",
        "split_moras",
        "count_moras",
        "download_model",
        "model_path",
        "cache_dir",
    ):
        assert hasattr(pymecari, name), name


# --------------------------------------------------------------------------- #
# mcorpus compatibility hook (byte-exact comparison lives in tests/compatibility).
# --------------------------------------------------------------------------- #


def _find_engine(analyzer: Analyzer) -> object:
    from pymecari._native import NativeEngine

    candidates: list[object] = []
    if hasattr(analyzer, "__dict__"):
        candidates.extend(vars(analyzer).values())
    for cls in type(analyzer).__mro__:
        for slot in getattr(cls, "__slots__", ()):
            if hasattr(analyzer, slot):
                candidates.append(getattr(analyzer, slot))
    for value in candidates:
        if isinstance(value, NativeEngine):
            return value
    pytest.fail("Analyzer holds no pymecari._native.NativeEngine attribute")


def test_native_engine_has_analyze_corpus() -> None:
    from pymecari._native import NativeEngine

    assert callable(getattr(NativeEngine, "analyze_corpus", None))


@pytest.mark.model("prons_pitch")
def test_analyze_corpus(get_analyzer: Callable[[str], Analyzer]) -> None:
    engine = _find_engine(get_analyzer("prons_pitch"))
    out = engine.analyze_corpus(TEXT)  # type: ignore[attr-defined]
    assert isinstance(out, str)
    assert out.strip()
    ltsv = engine.analyze_corpus(TEXT, "ltsv")  # type: ignore[attr-defined]
    assert isinstance(ltsv, str)
    assert ltsv.strip()
