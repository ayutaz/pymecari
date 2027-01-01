"""Tests for the opt-in N-best benchmark and calibration helpers."""

from pathlib import Path

import pytest


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    import eval_nbest

    return eval_nbest


def row(bench, value, score):
    return bench.Candidate(value, score, 0)


def test_extract_candidate_shapes(bench):
    values = bench.extract_candidates(
        {"candidates": [{"reading": "キョウ", "score": 3}, {"pron": "きょー", "score": 2}]},
        k=2,
    )
    assert [item.value for item in values] == ["キョウ", "きょー"]
    assert [item.score for item in values] == [3.0, 2.0]
    assert bench.normalize("きょう") == bench.normalize("キョウ")


def test_extracts_the_current_analysis_candidate_object(bench):
    from pymecari.candidates import AnalysisCandidate

    values = bench.extract_candidates((AnalysisCandidate(rank=1, pron="もっか", score=None),), k=1)
    assert values[0].value == "もっか"
    assert values[0].score is None


def test_metrics_separate_top1_and_topk(bench):
    rows = [{"id": "a", "text": "a", "target": "あ"}, {"id": "b", "text": "b", "target": "い"}]
    candidates = [
        (row(bench, "う", 2), row(bench, "あ", 1)),
        (row(bench, "い", 2), row(bench, "え", 1)),
    ]
    metrics = bench._metrics(rows, candidates, 2)
    assert metrics["top1_accuracy"] == pytest.approx(0.5)
    assert metrics["topk_accuracy"] == pytest.approx(1.0)
    assert metrics["mrr"] == pytest.approx(0.75)
    assert metrics["score_rows"] == 2


def test_logistic_calibration_is_deterministic(bench):
    margins = [-2.0, -1.0, 1.0, 2.0, 3.0, -3.0]
    labels = [False, False, True, True, True, False]
    mapping = bench.fit_logistic(margins, labels)
    assert mapping is not None
    result = bench.calibration_metrics(margins, labels, mapping)
    assert result["available"] is True
    assert 0 <= result["brier"] <= 1
    assert 0 <= result["ece_10"] <= 1
    assert 0 <= result["average_precision"] <= 1


def test_calibration_refuses_one_class_or_short_data(bench):
    assert bench.fit_logistic([1.0, 2.0, 3.0], [True, True, True]) is None
    assert bench.fit_logistic([1.0, 2.0], [True, False]) is None
    assert bench.calibration_metrics([], [], None)["available"] is False


def test_load_rows_rejects_duplicate_ids(bench, tmp_path):
    source = tmp_path / "rows.jsonl"
    source.write_text(
        '{"id":"same","text":"a","target":"あ"}\n{"id":"same","text":"b","target":"い"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate ids"):
        bench.load_rows(source)


def test_evaluate_uses_keyword_k_and_reports_latency(bench):
    class FakeAnalyzer:
        def analyze_nbest(self, text, *, k):
            return tuple(
                {"pron": value, "score": float(k - index)}
                for index, value in enumerate(("あ", "い"))
            )

    rows = [{"id": "a", "text": "朝", "target": "あ"}]
    performance, candidates = bench.evaluate(FakeAnalyzer(), rows, k=2)
    assert len(candidates) == 1
    assert candidates[0][0].value == "あ"
    assert performance["latency_s"]["p50"] >= 0
