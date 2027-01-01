"""Tests for the local, non-redistributing N-best input converter."""

from pathlib import Path

import pytest


@pytest.fixture
def prepare(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    import prepare_nbest_data

    return prepare_nbest_data


def write_sources(tmp_path: Path) -> tuple[Path, Path]:
    hard = tmp_path / "hard.tsv"
    hard.write_text(
        "id\tcategory\ttext\tpron\taccent\tnote\nh1\thomograph\t目下の課題\tモッカノカダイ\t\t\n",
        encoding="utf-8",
    )
    jvs = tmp_path / "jvs.csv"
    jvs.write_text(
        "base,text,kana\nj1,朝です,アサデス。\nj2,昼です,ヒルデス。\nj3,昼です,ヒルデス。\n",
        encoding="utf-8",
    )
    return hard, jvs


def test_build_deduplicates_and_rejects_cross_source_overlap(prepare, tmp_path):
    hard, jvs = write_sources(tmp_path)
    result = prepare.build(hard, jvs)
    assert result["calibration"]["rows"] == 1
    assert result["test"]["source_rows"] == 3
    assert result["test"]["rows"] == 2
    assert result["test"]["deduplicated_rows"] == 1
    assert result["normalized_text_overlap"] == 0

    jvs.write_text("base,text,kana\nj1,目下の課題,モッカノカダイ\n", encoding="utf-8")
    with pytest.raises(ValueError, match="overlap"):
        prepare.build(hard, jvs)


def test_check_only_manifest_has_no_sentence_text(prepare, tmp_path):
    hard, jvs = write_sources(tmp_path)
    report = prepare.build(hard, jvs)
    manifest = {
        key: value for key, value in report.items() if key not in {"calibration_rows", "test_rows"}
    }
    assert "目下" not in str(manifest)
    assert "朝です" not in str(manifest)
