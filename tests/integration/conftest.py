"""Fixtures for integration tests (real native library + real models).

``pymecari`` is imported lazily (inside fixtures/tests) so that collection works
even when the package is incomplete; ``tests/conftest.py`` skips the tests then.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult, PronPart

ALL_MODELS = ("readings", "readings_pitch", "prons", "prons_pitch")
PITCH_MODELS = ("readings_pitch", "prons_pitch")


def _download_allowed() -> bool:
    return os.environ.get("PYMECARI_TEST_ALLOW_DOWNLOAD", "") == "1"


@pytest.fixture(autouse=True)
def _offline_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Integration tests never hit the network unless downloads are allowed."""
    if _download_allowed():
        monkeypatch.delenv("PYMECARI_OFFLINE", raising=False)
    else:
        monkeypatch.setenv("PYMECARI_OFFLINE", "1")


class _AnalyzerPool:
    """Creates at most one Analyzer per model for the whole session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._analyzers: dict[str, Analyzer] = {}

    def get(self, name: str) -> Analyzer:
        with self._lock:
            analyzer = self._analyzers.get(name)
            if analyzer is None:
                from pymecari import Analyzer, models

                if not _download_allowed() and not models.is_cached(name):
                    pytest.skip(f"model {name!r} is not cached")
                analyzer = Analyzer(name, offline=not _download_allowed())
                self._analyzers[name] = analyzer
            return analyzer

    def close(self) -> None:
        with self._lock:
            for analyzer in self._analyzers.values():
                analyzer.close()
            self._analyzers.clear()


@pytest.fixture(scope="session")
def analyzer_pool() -> Iterator[_AnalyzerPool]:
    pool = _AnalyzerPool()
    yield pool
    pool.close()


@pytest.fixture(scope="session")
def get_analyzer(analyzer_pool: _AnalyzerPool) -> Callable[[str], Analyzer]:
    """``get_analyzer(name)`` -> the session-wide Analyzer for ``name``."""
    return analyzer_pool.get


@pytest.fixture(params=ALL_MODELS)
def model_name(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def analyzer(model_name: str, get_analyzer: Callable[[str], Analyzer]) -> Analyzer:
    return get_analyzer(model_name)


# --------------------------------------------------------------------------- #
# Invariants shared by every analysis result.
# --------------------------------------------------------------------------- #


def reconstruct(result: AnalysisResult) -> str:
    """leading_whitespace + surface of every token, then trailing_whitespace."""
    return (
        "".join(t.leading_whitespace + t.surface for t in result.tokens)
        + result.trailing_whitespace
    )


def is_kana_mora(mora: str) -> bool:
    """Same test as upstream IsKana on the first code point (kana or "ー")."""
    c = mora[:1]
    return bool(c) and ("ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヺ" or c == "ー")


def _needs_phrase(part: PronPart) -> bool:
    """A non-special part with a pronunciation belongs to some accent phrase."""
    return not part.is_special and part.pron != ""


def check_accent_phrases(result: AnalysisResult, text: str) -> None:
    """Invariants of AccentPhrase (docs/ARCHITECTURE.md section 10).

    Pauses (sil*, *) close a phrase and belong to no phrase; tokens made only of
    ∅ outside a phrase belong to none. A phrase may start inside a token, so two
    adjacent phrases may share (at most) one token.
    """
    from pymecari.types import AccentPhrase

    phrases = result.accent_phrases
    in_phrase: set[int] = set()
    prev: AccentPhrase | None = None
    for j, ap in enumerate(phrases):
        where = f"accent_phrase[{j}]={ap.text!r} in {text!r}"
        assert isinstance(ap, AccentPhrase), where
        assert ap.token_indices, where
        first, last = ap.token_indices[0], ap.token_indices[-1]
        assert tuple(ap.token_indices) == tuple(range(first, last + 1)), where
        assert 0 <= first <= last < len(result.tokens), where
        assert 0 <= ap.start <= ap.end <= len(text), where
        assert text[ap.start : ap.end] == ap.text, where
        assert ap.start == result.tokens[first].start, where
        assert ap.end == result.tokens[last].end, where
        assert all(is_kana_mora(m) for m in ap.moras), (where, ap.moras)
        assert ap.accent_type is None or 0 <= ap.accent_type <= len(ap.moras), (where, ap)
        if prev is not None:
            prev_last = prev.token_indices[-1]
            # Overlap of adjacent phrases is at most one token.
            assert first >= prev_last, (where, prev.token_indices, ap.token_indices)
            assert prev.start <= ap.start, where
        in_phrase.update(ap.token_indices)
        prev = ap

    for i, tok in enumerate(result.tokens):
        if any(_needs_phrase(p) for p in tok.pron_parts):
            assert i in in_phrase, (
                f"token[{i}]={tok.surface!r} with pron {tok.pron!r} is in no accent phrase "
                f"of {text!r}"
            )


def check_invariants(result: AnalysisResult, text: str) -> None:  # noqa: PLR0915
    """Asserts the structural invariants of the public result types."""
    from pymecari.types import AnalysisResult, ModelInfo, PronPart, Token

    assert isinstance(result, AnalysisResult)
    assert result.text == text
    assert isinstance(result.normalized_text, str)
    assert isinstance(result.tokens, tuple)
    assert isinstance(result.model, ModelInfo)
    assert result.has_pitch_accent == result.model.has_pitch_accent

    raw = text.encode("utf-8")
    norm = result.normalized_text
    norm_raw = norm.encode("utf-8")

    prev_end = 0
    prev_norm_end = 0
    for i, tok in enumerate(result.tokens):
        where = f"token[{i}]={tok.surface!r} in {text!r}"
        assert isinstance(tok, Token), where
        # Offsets are ordered and do not overlap.
        assert 0 <= tok.start <= tok.end <= len(text), where
        assert prev_end <= tok.start, f"{where}: overlaps the previous token"
        assert 0 <= tok.norm_start <= tok.norm_end <= len(norm), where
        assert prev_norm_end <= tok.norm_start, f"{where}: overlaps in normalized_text"
        # str and byte offsets describe the same slice.
        assert text[tok.start : tok.end] == tok.surface, where
        assert raw[tok.byte_start : tok.byte_end].decode("utf-8") == tok.surface, where
        assert len(text[: tok.start].encode("utf-8")) == tok.byte_start, where
        assert norm[tok.norm_start : tok.norm_end] == tok.normalized_surface, where
        assert (
            norm_raw[tok.norm_byte_start : tok.norm_byte_end].decode("utf-8")
            == tok.normalized_surface
        ), where
        # leading_whitespace is exactly the original text between tokens.
        assert text[prev_end : tok.start] == tok.leading_whitespace, where
        assert tok.semiotic_type is None or isinstance(tok.semiotic_type, str), where
        assert isinstance(tok.pron_parts, tuple), where
        for part in tok.pron_parts:
            assert isinstance(part, PronPart), where
            assert isinstance(part.pron, str), where
            assert isinstance(part.moras, tuple), where
            if result.has_pitch_accent:
                if part.has_accent:
                    assert part.accent_type is not None, where
                    # Nucleus position inside this part (0 = no fall in this part),
                    # counted in kana moras only.
                    n_kana = sum(1 for m in part.moras if is_kana_mora(m))
                    assert 0 <= part.accent_type <= n_kana, (where, part)
                else:
                    assert part.accent_type is None, (where, part)
            else:
                assert part.has_accent is False, (where, part)
                assert part.accent_type is None, (where, part)
        assert tok.pron == "".join(p.pron for p in tok.pron_parts if not p.is_special), where
        prev_end = tok.end
        prev_norm_end = tok.norm_end

    assert text[prev_end:] == result.trailing_whitespace
    assert reconstruct(result) == text
    assert isinstance(result.pron, str)

    phrases = result.accent_phrases
    assert isinstance(phrases, tuple)
    if not result.has_pitch_accent:
        assert phrases == ()
    else:
        check_accent_phrases(result, text)

    data = result.to_dict()
    dumped = json.dumps(data, ensure_ascii=False)
    assert json.loads(dumped)["text"] == text
    loaded = json.loads(result.to_json())
    assert isinstance(loaded, dict)
    assert loaded["text"] == text


@pytest.fixture(scope="session")
def invariants() -> Callable[[AnalysisResult, str], None]:
    """``invariants(result, text)`` asserts the shared structural invariants."""
    return check_invariants


def as_plain(result: AnalysisResult) -> Any:
    """A comparable, JSON-like snapshot of a result."""
    return json.loads(json.dumps(result.to_dict(), ensure_ascii=False))


@pytest.fixture(scope="session")
def snapshot() -> Callable[[AnalysisResult], Any]:
    return as_plain
