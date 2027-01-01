"""The review example must pick the same rows that change effective overrides."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pymecari import ContextDictionary, ContextRule


@pytest.fixture
def review_module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))
    import review_readings

    return review_readings


def cases():
    return [
        {"id": "1", "text": "目下の人"},
        {"id": "2", "text": "目下の課題"},
        {"id": "3", "text": "夜道に人気がない。"},
        {"id": "4", "text": "何も変わらない。"},
    ]


def dictionaries():
    return ContextDictionary([ContextRule("目下", "もっか")]), ContextDictionary(
        [
            ContextRule("目下", "もっか", right="の課題"),
            ContextRule("目下", "めした", right="の人"),
            ContextRule("人気", "ひとけ", left="夜道に"),
            ContextRule("人気", "にんき", right="がない"),
        ]
    )


def test_review_conflict_and_changed_reason(review_module):
    old, new = dictionaries()
    rows = list(review_module.review(cases(), old, new))
    assert [(r["id"], r["reprocess"], r["conflict"]) for r in rows] == [
        ("1", True, False),
        ("2", False, False),
        ("3", False, True),
    ]
    assert json.loads(rows[2]["after"])[0]["override"] is None
    assert json.loads(rows[0]["after"])[0]["rules"][0]["right"] == "の人"
    reversed_rows = list(review_module.review(cases(), new, old))
    assert reversed_rows[0]["reprocess"]


@pytest.mark.parametrize("suffix", [".jsonl", pytest.param(".parquet", marks=pytest.mark.arrow)])
def test_review_roundtrip_and_selective_recompute(tmp_path, review_module, suffix):
    if suffix == ".parquet":
        import pyarrow.parquet as pq
    source = tmp_path / ("in" + suffix)
    report = tmp_path / ("report" + suffix)
    changed = tmp_path / ("changed" + suffix)
    old, new = dictionaries()
    before, after = old.save(tmp_path / "a.context.json"), new.save(tmp_path / "b.context.json")
    with review_module.output(source, report=False) as append:
        for row in cases():
            append(row)
    review_module.run(source, before, after, report, changed)
    if suffix == ".parquet":
        rows = pq.read_table(report).to_pylist()
    else:
        rows = list(review_module.read_rows(report))
    assert rows == list(review_module.review(cases(), old, new))
    partial = {r["id"]: old.find(r["text"]) for r in cases()}
    changes = list(review_module.read_rows(changed))
    assert changes == cases()[:1]
    partial.update({r["id"]: new.find(r["text"]) for r in changes})
    assert partial == {r["id"]: new.find(r["text"]) for r in cases()}
    with pytest.raises(FileExistsError):
        review_module.run(source, before, after, report, changed)


def test_review_invalid_input_never_installs_partial_files(tmp_path, review_module):
    source = tmp_path / "in.jsonl"
    report, changed = tmp_path / "out.jsonl", tmp_path / "changes.jsonl"
    source.write_text('{"id":"1","text":"目下の人"}\n' * 2, encoding="utf-8")
    old, new = dictionaries()
    before, after = old.save(tmp_path / "a.context.json"), new.save(tmp_path / "b.context.json")
    with pytest.raises(ValueError, match="row 2"):
        review_module.run(source, before, after, report, changed)
    assert not changed.exists()
    assert not report.exists()
    with pytest.raises(ValueError, match="distinct"):
        review_module.run(source, before, after, report, report)


def test_second_destination_created_mid_run_is_not_overwritten(
    tmp_path, review_module, monkeypatch
):
    source = tmp_path / "in.jsonl"
    report, changed = tmp_path / "out.jsonl", tmp_path / "changes.jsonl"
    source.write_text(json.dumps(cases()[0]) + "\n", encoding="utf-8")
    old, new = dictionaries()
    before, after = old.save(tmp_path / "a.context.json"), new.save(tmp_path / "b.context.json")
    link = review_module.os.link

    def raced_link(src, dst):
        if dst == changed:
            changed.write_bytes(b"other writer")
        link(src, dst)

    monkeypatch.setattr(review_module.os, "link", raced_link)
    with pytest.raises(FileExistsError):
        review_module.run(source, before, after, report, changed)
    assert not report.exists()
    assert changed.read_bytes() == b"other writer"
