"""Pinned external score invariants, with optional benchmark dependencies."""

from pathlib import Path

import pytest


@pytest.fixture
def external(monkeypatch):
    pytest.importorskip("rapidfuzz")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    import eval_external

    return eval_external


def test_alignment(external):
    assert external.target_match("コ<カ>イ", "コカイ")
    assert not external.target_match("コ<カ>イ", "コガイ")
    assert not external.target_match("コ<カ>イ", "コイ")
    assert not external.target_match("コ<カナ>イ", "コカアナイ")
    assert external.target_match("コカイ", "コカイ") is None
    assert external.target_match("<カ><ナ>", "カナ") is None


def test_scoring(external, tmp_path):
    result = external.score([("今日", "キョウ"), ("朝", "アサ")], ["きょー", ""])
    assert result["rows"] == 2
    assert result["empty"] == 1
    assert result["strict_hits"] == 0
    assert result["loose_hits"] == 1
    assert result["mora_edits"] == 3
    file = tmp_path / "data"
    file.write_bytes(b"x")
    with pytest.raises(ValueError, match="hash"):
        external.load("jvs", file)
    with pytest.raises(ValueError, match="zip"):
        external.score([("朝", "アサ")], [])


@pytest.mark.arrow
def test_order_and_count(tmp_path, monkeypatch):
    import sys

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    pa = pytest.importorskip("pyarrow")
    monkeypatch.setitem(sys.modules, "psutil", None)
    import bench_cli_parquet as bench
    import pyarrow.parquet as pq

    src = tmp_path / "source.parquet"
    out = tmp_path / "out.parquet"
    pq.write_table(pa.table({"id": [1, 2], "text": ["朝", "夜"]}), src)
    pq.write_table(pa.table({"id": [1, 2], "pron": ["あさ", "よる"]}), out)
    assert bench.verify(src, out) == (2, 2, 0)
    for ids in ([2, 1], [1], [1, 2, 3]):
        pq.write_table(pa.table({"id": ids, "pron": ["x"] * len(ids)}), out)
        with pytest.raises(ValueError, match="mismatch"):
            bench.verify(src, out)


def test_hard_cases_partition(external):
    categories = []
    source = Path(__file__).resolve().parents[2] / "benchmarks/data/hard_readings.tsv"
    examples = external.load("hard", source, categories=categories)
    assert len(examples) == len(categories) == external.SOURCES["hard"][1]
    assert {"numeral", "homograph", "kanji_rare"} <= set(categories)


def test_edit_patterns_keep_target_and_spelling_separate(external):
    refs = [("", "ワ<ア>"), ("", "<キ>ョー"), ("", "ア<カ>"), ("", "キョー"), ("", "ネコ")]
    hyps = ["はあ", "きょう", "あが", "きょ", "ねこ"]
    assert external.mismatch_reasons(refs, hyps) == {
        "strict_miss": 4,
        "target_ok_strict_miss": 2,
        "target_miss": 1,
        "only_particle_like_substitutions": 1,
        "only_long_vowel_substitutions": 1,
    }
    assert external.score(refs, hyps)["strict_hits"] == 1
