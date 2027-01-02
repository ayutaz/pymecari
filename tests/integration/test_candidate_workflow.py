"""Installed ABI regression checks for path review and model validation."""

from __future__ import annotations

import itertools
import math

import pytest

from pymecari import _native, validate_model
from pymecari.errors import AnalysisError, ModelLoadError
from pymecari.review_index import ReviewIndex

MODELS = ("readings", "readings_pitch", "prons", "prons_pitch", "tenji")


@pytest.mark.parametrize("model", MODELS)
def test_sentence_start_features_and_candidate_order(get_analyzer, model):
    """Preserve the pinned model's ranking, including its known misreadings.

    A truncated left context at position zero changes the winning path for
    these inputs. Alternating contexts also exercises sentence-local reuse.
    """
    if not _native.has_nbest_api():
        pytest.skip("N-best requires native ABI minor 12")
    analyzer = get_analyzer(model)
    texts = ["末尾が改行", "目下の人にも丁寧な言葉づかいをする。", "人気の映画", "人気のない夜道"]
    expected = [("すえお", "まつび"), ("もくか", "もっか"), ("にんき", "ひとけ")]
    if model == "tenji":
        expected[1] = ("もっか", "もくか")
    single = [analyzer.analyze_nbest(t, k=2) for t in texts]
    for paths, prefixes in zip(single[:3], expected, strict=True):
        assert len(paths) == 2
        for path, prefix in zip(paths, prefixes, strict=True):
            assert path.pron.startswith(prefix)
    assert single[3][0].pron == "ひとけのないよみち"
    assert analyzer.analyze_nbest_batch(texts + texts[::-1], k=2, num_threads=2) == (
        single + single[::-1]
    )


@pytest.mark.parametrize("model", MODELS)
def test_candidate_path_order_and_preflight(get_analyzer, model):
    analyzer = get_analyzer(model)
    if not _native.has_nbest_api():
        pytest.skip("N-best requires native ABI minor 12")
    report = validate_model(model, offline=True)
    assert report["trusted"]
    assert report["sha256"] == report["expected_sha256"]
    assert report["native"]["has_pitch_accent"] is analyzer.model_info.has_pitch_accent
    for text in ("目下の課題です。", "", "　", "😀東京abc", "ＡＢＣ１２３　", "𠮷野"):
        reference = analyzer.analyze(text).pron
        for k in (1, 5):
            paths = analyzer.analyze_nbest(text, k=k)
            assert 1 <= len(paths) <= k
            assert paths[0].pron == reference
            assert [path.rank for path in paths] == list(range(1, len(paths) + 1))
            assert all(path.score is not None and math.isfinite(path.score) for path in paths)
            assert all(a.score >= b.score for a, b in itertools.pairwise(paths))
    with pytest.raises(AnalysisError):
        analyzer.analyze_nbest("東京", k=3, max_output_bytes=1)
    with pytest.raises(ValueError, match="max_output_bytes"):
        analyzer.analyze_nbest("東京", k=3, max_output_bytes=2**64)


def test_candidate_review_and_parallel_order(get_analyzer, tmp_path):
    analyzer = get_analyzer("prons_pitch")
    if not _native.has_nbest_api():
        pytest.skip("N-best requires native ABI minor 12")
    texts = ["目下の課題です。", "東京", "今日の天気。"] * 4
    expected = [analyzer.analyze_nbest(text, k=5) for text in texts]
    assert analyzer.analyze_nbest_batch(texts, k=5, num_threads=2) == expected
    assert list(analyzer.analyze_nbest_iter(texts, k=5, batch_size=3)) == expected
    span = analyzer.analyze_ambiguity(texts[0], k=5).spans[0]
    assert span.surface == "目下"
    assert "もっか" in span.readings
    src = tmp_path / "data.jsonl"
    src.write_text('{"id":"one","text":"目下の課題です。"}\n', encoding="utf-8")
    db = tmp_path / "review.sqlite"
    with ReviewIndex.ingest(src, db, analyzer=analyzer) as index:
        assert index.page()[0]["status"] == "pending"
        index.set_status("one", "approved")
    with ReviewIndex.ingest(src, db, analyzer=analyzer) as index:
        assert index.page()[0]["status"] == "approved"


def test_preflight_rejects_truncated_file(tmp_path):
    if not _native.has_model_validation_api():
        pytest.skip("Model validation requires native ABI minor 11")
    broken = tmp_path / "truncated.bin"
    broken.write_bytes(b"\xfd7zXZ\x00")
    with pytest.raises(ModelLoadError):
        validate_model(broken)
