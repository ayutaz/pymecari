"""Validate human-reviewed dictionary additions and the affected-row handoff."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pymecari import ContextDictionary, ContextRule, ReadingOverride


@pytest.fixture
def corrections(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))
    import apply_corrections

    return apply_corrections


def entry(**changes):
    return {
        "id": "a",
        "text": "🙂目下の人",
        "start": 1,
        "end": 3,
        "surface": "目下",
        "pron": "めした",
        "right": "の人",
        "accent_type": 0,
        "approved": True,
        "reason": "上下関係を表す名詞",
        **changes,
    }


@pytest.mark.parametrize("suffix", [".jsonl", pytest.param(".parquet", marks=pytest.mark.arrow)])
def test_import_and_review(corrections, tmp_path, suffix):
    import review_readings

    history = tmp_path / ("history" + suffix)
    source = tmp_path / ("source" + suffix)
    original = tmp_path / "base.context.json"
    dest = tmp_path / "new.context.json"
    old = ContextDictionary([ContextRule("目下", "もっか")])
    old.save(original)
    source_rows = [{"id": "a", "text": entry()["text"]}, {"id": "b", "text": "目下の課題"}]
    for path, rows in ((source, source_rows), (history, [entry(), entry()])):
        if suffix == ".parquet":
            import pyarrow as pa
            import pyarrow.parquet as pq

            pq.write_table(pa.Table.from_pylist(rows), path)
        else:
            path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    corrections.run(source, history, original, dest)
    new = ContextDictionary.load(dest)
    assert new.find(entry()["text"]) == [ReadingOverride(1, 3, "めした", 0)]
    assert len(list(new)) == 2
    assert [r["id"] for r in review_readings.review(source_rows, old, new)] == ["a"]
    with pytest.raises(FileExistsError):
        corrections.run(source, history, original, original)
    assert list(ContextDictionary.load(original)) == list(old)


@pytest.mark.parametrize(
    "changes",
    [
        {"approved": False},
        {"approved": 1},
        {"approved": "true"},
        {"reason": " "},
        {"surface": "人気"},
        {"start": True},
        {"end": 10},
        {"right": ""},
        {"left": "別"},
        {"accent_type": False},
        {"accent_type": -1},
        {"accent_type": 4},
        {"pron": "めした1"},
        {"pron": "メシタ"},
    ],
)
def test_invalid_corrections(corrections, changes):
    with pytest.raises(ValueError, match="correction 1"):
        corrections.build(ContextDictionary([]), [entry(**changes)], [entry()])


@pytest.mark.parametrize("suffix", [".jsonl", pytest.param(".parquet", marks=pytest.mark.arrow)])
@pytest.mark.parametrize("accent", [None, 0, 2, 3])
def test_accent_counts_moras_before_publication(tmp_path, corrections, suffix, accent):
    source, history = tmp_path / "input.jsonl", tmp_path / ("corrections" + suffix)
    base, dest = tmp_path / "old.context.json", tmp_path / "new.context.json"
    ContextDictionary([]).save(base)
    row = entry(pron="きょー", accent_type=accent)
    source.write_text(json.dumps(row), encoding="utf-8")
    if suffix == ".parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq

        pq.write_table(pa.Table.from_pylist([row]), history)
    else:
        history.write_text(json.dumps(row), encoding="utf-8")
    if accent == 3:
        with pytest.raises(ValueError, match=r"correction 1.*id 'a'.*mora"):
            corrections.run(source, history, base, dest)
        assert not dest.exists()
    else:
        corrections.run(source, history, base, dest)
        assert ContextDictionary.load(dest).find(row["text"])[0].accent_type == accent


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([], "missing source"),
        ([entry(text="目下の人")], "source text changed"),
        ([entry(), entry()], "unique string id"),
    ],
)
def test_stale_or_duplicate_source(corrections, rows, error):
    with pytest.raises(ValueError, match=error):
        corrections.build(ContextDictionary([]), [entry()], rows)


def test_conflict_and_shadowed(corrections):
    for right in ["の人", "の"]:
        base = ContextDictionary([ContextRule("目下", "もっか", right="の人")])
        with pytest.raises(ValueError, match="conflicting or shadowed"):
            corrections.build(base, [entry(right=right)], [entry()])


def test_multiple_spans_and_no_accent(corrections):
    first = entry(text="🙂目下の人と目下の課題", accent_type=None)
    second = {**first, "start": 6, "end": 8, "pron": "もっか", "right": "の課題"}
    result = corrections.build(ContextDictionary([]), [first, second], [first])
    assert result.find(first["text"]) == [
        ReadingOverride(1, 3, "めした"),
        ReadingOverride(6, 8, "もっか"),
    ]


def test_duplicate_approval_key(corrections, tmp_path):
    history = tmp_path / "history.jsonl"
    history.write_text('{"approved":false,"approved":true}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON"):
        list(corrections.read_rows(history, all_columns=True))
