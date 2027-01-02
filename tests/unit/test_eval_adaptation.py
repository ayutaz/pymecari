"""Tests for the offline adaptation comparison (no native runtime required)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture
def bench(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    import eval_adaptation

    return eval_adaptation


def result(text, tokens, accent=0):
    return SimpleNamespace(
        text=text,
        pron="".join(p for _, _, p in tokens),
        tokens=[SimpleNamespace(start=i, end=j, pron=p) for i, j, p in tokens],
        accent_phrases=[SimpleNamespace(start=0, end=len(text), pron="かな", accent_type=accent)],
    )


def test_target_cannot_match_another_word(bench):
    r = result("ひとけと人気", [(0, 3, "ひとけ"), (3, 4, "と"), (4, 5, "にん"), (5, 6, "き")])
    assert bench.target_pron(r, "人気") == "にんき"


@pytest.mark.parametrize("tokens", [[(0, 3, "もっかの")], [(1, 2, "か")], [(0, 1, "も")], []])
def test_target_rejects_partial_spans(bench, tokens):
    assert bench.target_pron(result("目下の", tokens), "目下") is None


def test_control_includes_missing_vs_flat_accent(bench):
    rows = [{"id": "c1", "group": "control", "text": "仮名"}]
    base = SimpleNamespace(analyze=lambda t: result(t, [(0, 2, "かな")]))
    base.analyze_with = lambda t, dictionary: base.analyze(t)
    other = SimpleNamespace(analyze=lambda t: result(t, [(0, 2, "かな")], accent=None))
    assert bench.evaluate(rows, base, base)["changed_controls"] == []
    assert bench.evaluate(rows, base, other)["changed_controls"] == ["c1"]
    changes = bench.quantization_changes(
        bench.evaluate(rows, base, base), bench.evaluate(rows, base, other)
    )
    assert changes == {"pron": [], "phrases": ["c1"], "targets": []}
    base.analyze_with = lambda t, dictionary: other.analyze(t)
    assert bench.evaluate(rows, base, base)["changed_fixed_controls"] == ["c1"]


def test_sample_cases_and_duplicate_rejection(bench, tmp_path):
    cases = bench.load_cases(bench.CASES)
    assert {r["target"] for r in cases if r["group"] == "target"} == {"目下", "人気"}
    data = bench.CASES.read_text(encoding="utf-8")
    path = tmp_path / "duplicate.tsv"
    path.write_text(data + data.splitlines()[1] + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate ID or sentence"):
        bench.load_cases(path)


def test_review_counts_missed_errors_and_unnecessary_changes(bench):
    rows = [
        {"id": str(i), "group": "target", "text": "人気", "target": "人気", "pron": p}
        for i, p in enumerate(["ひとけ", "にんき", "ひとけ", "にんき"])
    ]
    context = object()
    suggestions = iter(["ひとけ", "ひとけ", "にんき", "にんき"])
    base = SimpleNamespace(analyze=lambda t: result(t, [(0, 2, "にんき")]))
    base.analyze_with = lambda t, dictionary: (
        result(t, [(0, 2, next(suggestions))]) if dictionary is context else base.analyze(t)
    )
    assert bench.evaluate(rows, base, base, context)["context_review"] == {
        "true_positive": ["0"],
        "false_positive": ["1"],
        "false_negative": ["2"],
        "true_negative": ["3"],
    }


def test_regression_separates_changes_outside_targets(bench, tmp_path):
    corpus = tmp_path / "examples.jsonl"
    corpus.write_text('{"id":"a","text":"人気"}\n{"id":"b","text":"名前"}\n', encoding="utf-8")
    base = SimpleNamespace(analyze=lambda t: result(t, [(0, 2, "まえ")]))
    other = SimpleNamespace(analyze=lambda t: result(t, [(0, 2, "あと")]))
    report = bench.regression(corpus, base, other, {"人気"})
    assert report["total"] == report["pron_changed"] == 2
    assert report["other_pron_changed"] == 1
    assert report["other_total"] == 1
    assert report["other_phrases_changed"] == report["phrases_changed"] == 0
    assert [row["id"] for row in report["changes"]] == ["a", "b"]


def test_release_cases_are_independent(bench):
    import json
    import re
    from pathlib import Path

    study = Path(__file__).resolve().parents[2] / "docs/design/v0.6.0-uptraining.json"
    data = json.loads(study.read_text(encoding="utf-8"))
    prior = {
        re.sub(r"\[([^]]+)\]\{[^}]+\}", r"\1", t) for t in data["training"] + data["validation"]
    }
    prior.update(t for t, _ in data["examples"])
    prior.update(r["text"] for r in bench.load_cases(bench.CASES))
    release = bench.load_cases(bench.RELEASE_CASES)
    assert prior.isdisjoint(r["text"] for r in release)
    assert len(release) == 16
    assert sum(r["group"] == "control" for r in release) == 8


def test_release_input_hashes(bench, tmp_path, monkeypatch):
    import json

    path = bench.RELEASE_CASES
    meta = path.parents[2] / "tests/data/golden/meta.json"
    digest = json.loads(meta.read_text(encoding="utf-8"))["models"]["prons_pitch"]["sha256"]
    base = tmp_path / "base.bin"
    base.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="release baseline"):
        bench.validate_release_inputs(base, path)
    real_hash = bench.sha256
    monkeypatch.setattr(bench, "sha256", lambda p: digest if p == base else real_hash(p))
    bench.validate_release_inputs(base, path)
    monkeypatch.setattr(bench, "sha256", lambda p: digest)
    with pytest.raises(ValueError, match="reserved evaluation set"):
        bench.validate_release_inputs(base, path)


def test_holdouts_are_separate_and_unchanged(bench, tmp_path, monkeypatch):
    bench.validate_splits()
    assert len(bench.load_cases(bench.SECOND_CASES)) == len(bench.load_cases(bench.RELEASE_CASES))
    monkeypatch.setattr(bench, "SECOND_CASES", bench.CASES)
    with pytest.raises(ValueError, match="across splits"):
        bench.validate_splits()


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_second_holdout_binds_all_inputs(bench, tmp_path, monkeypatch, machine):
    monkeypatch.setattr(bench.platform, "machine", lambda: machine)
    monkeypatch.setattr(bench.platform, "system", lambda: "Linux")
    import json

    selected = json.loads((bench.FROZEN / "adapt-selection-v2.json").read_bytes())["candidate"]
    historical_upstream = selected["upstream"]
    selected["upstream"] = (
        (bench.CASES.parents[2] / "native/UPSTREAM_COMMIT").read_text(encoding="ascii").strip()
    )
    x86 = selected["unquantized_sha256"]
    arm = json.loads(bench.CASES.with_name("adaptation_linux_aarch64.json").read_bytes())[
        "unquantized_sha256"
    ]
    assert arm != x86
    selected["unquantized_sha256"] = arm if machine == "aarch64" else x86
    args = SimpleNamespace(
        base=tmp_path / "base.bin",
        candidate=tmp_path / "candidate.bin",
        unquantized=tmp_path / "unquantized.bin",
        context_dict=bench.CASES.with_name("adaptation.context.json"),
        regression=bench.CASES.parents[2] / "tests/data/golden/prons_pitch.jsonl",
    )
    models = {
        args.base: selected["base_sha256"],
        args.candidate: selected["sha256"],
        args.unquantized: selected["unquantized_sha256"],
    }
    report = tmp_path / "report.json"
    report.write_text(json.dumps(selected), encoding="utf-8")
    real = bench.sha256
    monkeypatch.setattr(bench, "sha256", lambda p: models[p] if p in models else real(p))
    bench.validate_frozen_candidate(args)
    with monkeypatch.context() as patch:
        patch.setitem(models, args.unquantized, x86 if machine == "aarch64" else arm)
        with pytest.raises(ValueError, match="frozen unquantized"):
            bench.validate_frozen_candidate(args)
    for path in [
        *models,
        args.context_dict,
        args.regression,
        bench.CASES.with_name("adaptation_train.jsonl"),
        bench.CASES.with_name("adaptation_dev.jsonl"),
    ]:
        with monkeypatch.context() as patch:
            patch.setitem(models, path, "wrong")
            with pytest.raises(ValueError, match="requires the frozen"):
                bench.validate_frozen_candidate(args)
    report.write_text(json.dumps({**selected, "upstream": historical_upstream}), encoding="utf-8")
    with pytest.raises(ValueError, match="upstream"):
        bench.validate_frozen_candidate(args)
    report.write_text(json.dumps({**selected, "optimizer": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="optimizer"):
        bench.validate_frozen_candidate(args)
