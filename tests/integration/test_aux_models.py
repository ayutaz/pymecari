"""Auxiliary models of the release: the foreign_to_kana model embedded in the
analysis models (Analyzer.foreign_to_kana) and the pronunciation aligner
(pymecari.PronAligner, mecari_pron_aligner.bin)."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer, PronAligner


@pytest.fixture(autouse=True)
def _needs_aux_api() -> None:
    from pymecari import _native

    if not _native.has_aux_api():
        pytest.skip("native library without the auxiliary-model API (C ABI v1 minor >= 4)")


@pytest.fixture(scope="module")
def aligner() -> Iterator[PronAligner]:
    from pymecari import PronAligner, models

    allow = os.environ.get("PYMECARI_TEST_ALLOW_DOWNLOAD", "") == "1"
    if not allow and not models.is_cached("pron_aligner"):
        pytest.skip("model 'pron_aligner' is not cached")
    with PronAligner(offline=not allow) as a:
        yield a


# --------------------------------------------------------------------------- foreign_to_kana


def test_foreign_to_kana(analyzer: Analyzer) -> None:
    words = analyzer.foreign_to_kana("emperor  world\tPython")
    assert [w for w, _ in words] == ["emperor", "world", "Python"]
    assert words[0] == ("emperor", "えんぺらー")
    for _, kana in words:
        assert kana
        assert all("ぁ" <= c <= "ゖ" or c == "ー" for c in kana), kana


@pytest.mark.parametrize("text", ["", " ", "\t \t", "日本語", "123", "a" * 300, "é", "𝐀"])
def test_foreign_to_kana_odd_inputs(analyzer: Analyzer, text: str) -> None:
    words = analyzer.foreign_to_kana(text)
    assert isinstance(words, list)
    for surface, kana in words:
        assert surface
        assert kana is None or isinstance(kana, str)
    assert [w for w, _ in words] == text.replace("\t", " ").split()


def test_foreign_to_kana_errors(analyzer: Analyzer) -> None:
    from pymecari import AnalysisError

    with pytest.raises(TypeError):
        analyzer.foreign_to_kana(b"emperor")  # type: ignore[arg-type]
    with pytest.raises(AnalysisError, match="UTF-8"):
        analyzer.foreign_to_kana("\ud800")


def test_foreign_to_kana_threads(analyzer: Analyzer) -> None:
    expected = analyzer.foreign_to_kana("emperor world")
    results: list[object] = []

    def run() -> None:
        results.extend(analyzer.foreign_to_kana("emperor world") for _ in range(20))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [expected] * 160


def test_foreign_to_kana_closed() -> None:
    from pymecari import Analyzer, PymecariError, models

    allow = os.environ.get("PYMECARI_TEST_ALLOW_DOWNLOAD", "") == "1"
    if not allow and not models.is_cached("readings"):
        pytest.skip("model 'readings' is not cached")
    a = Analyzer("readings", offline=not allow)
    a.close()
    with pytest.raises(PymecariError):
        a.foreign_to_kana("emperor")


# --------------------------------------------------------------------------- PronAligner


def test_align(aligner: PronAligner) -> None:
    r = aligner.align("東京", "とうきょう")
    assert r.pairs == (("東", "とう"), ("京", "きょう"))
    assert r.aligned
    assert r.cost is not None
    assert r.cost > 0
    assert r.to_dict() == {
        "surface": "東京",
        "pron": "とうきょう",
        "pairs": [["東", "とう"], ["京", "きょう"]],
        "cost": r.cost,
    }
    # A part starting with "ー" marks a doubtful pronunciation.
    assert aligner.align("武井", "たけー").pairs == (("武", "たけ"), ("井", "ー"))


def test_align_robust(aligner: PronAligner) -> None:
    r = aligner.align("千温の", "ちはるの", robust=True)
    assert ("温", "はる") in r.pairs


def test_align_not_found(aligner: PronAligner) -> None:
    r = aligner.align("xyz", "あいう")
    assert not r.aligned
    assert r.cost is None
    assert "".join(s for s, _ in r.pairs) == "xyz"
    assert "".join(p for _, p in r.pairs) == "あいう"


@pytest.mark.parametrize(
    ("surface", "pron"),
    [("", ""), ("", "あ"), ("あ", ""), ("ア", "あ"), ("a" * 200, "あ" * 200), ("𝐀", "あ")],
)
def test_align_odd_inputs(aligner: PronAligner, surface: str, pron: str) -> None:
    r = aligner.align(surface, pron)
    if r.aligned:
        assert "".join(s for s, _ in r.pairs) == surface
        assert "".join(p for _, p in r.pairs) == pron
    aligner.align(surface, pron, robust=True)


@pytest.mark.parametrize(
    ("surface", "reading", "pron"),
    [
        ("武井", "たけい", "たけい"),
        ("女王", "じょおう", "じょおー"),
        ("東京", "とうきょう", "とーきょー"),
    ],
)
def test_to_pron(aligner: PronAligner, surface: str, reading: str, pron: str) -> None:
    assert aligner.to_pron(surface, reading) == pron
    assert isinstance(aligner.to_pron(surface, reading, for_tenji=True), str)


def test_aligner_errors(aligner: PronAligner) -> None:
    from pymecari import AnalysisError

    with pytest.raises(TypeError):
        aligner.align("東京", None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        aligner.to_pron(1, "あ")  # type: ignore[arg-type]
    with pytest.raises(AnalysisError, match="UTF-8"):
        aligner.align("\ud800", "あ")


def test_aligner_threads(aligner: PronAligner) -> None:
    expected = aligner.align("東京", "とうきょう")
    results: list[object] = []

    def run() -> None:
        results.extend(aligner.align("東京", "とうきょう") for _ in range(50))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [expected] * 400


def test_aligner_model_path_and_close(aligner: PronAligner, tmp_path: object) -> None:
    from pathlib import Path

    from pymecari import ModelLoadError, ModelNotFoundError, PronAligner, PymecariError

    a = PronAligner(model_path=aligner.path)
    assert a.align("東京", "とうきょう") == aligner.align("東京", "とうきょう")
    assert "open" in repr(a)
    a.close()
    a.close()
    assert a.closed
    with pytest.raises(PymecariError):
        a.align("東京", "とうきょう")

    assert isinstance(tmp_path, Path)
    bad = tmp_path / "bad.bin"
    bad.write_bytes(Path(aligner.path).read_bytes()[:1000])
    with pytest.raises(ModelLoadError):
        PronAligner(model_path=bad)
    with pytest.raises(ModelNotFoundError):
        PronAligner(model_path=tmp_path / "missing.bin")


def test_analyzer_rejects_aux_model() -> None:
    from pymecari import Analyzer

    with pytest.raises(ValueError, match="PronAligner"):
        Analyzer("pron_aligner")
