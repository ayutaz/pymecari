"""SQLite dataset review sidecar tests."""

from __future__ import annotations

import json
import sqlite3

import pytest

from pymecari.review_index import ReviewIndex
from pymecari.types import ModelInfo


class _FakeModelInfo:
    def to_dict(self):
        return {"name": "fake", "release": "test", "sha256": "abc"}


class _FakeCandidate:
    def __init__(self, pron, rank):
        self.pron, self.rank = pron, rank

    def to_dict(self):
        return {"rank": self.rank, "pron": self.pron, "score": -self.rank}


class _FakeAmbiguity:
    def __init__(self, text):
        self.text = text

    def to_dict(self):
        return {
            "text": self.text,
            "normalized_text": self.text,
            "spans": [{"start": 0, "end": 1, "surface": self.text[:1], "readings": ["a", "b"]}],
            "candidate_count": 2,
            "truncated": False,
        }


class _FakeAnalyzer:
    model_info = _FakeModelInfo()

    def analyze_nbest(self, text, *, k):
        return tuple(_FakeCandidate(text, rank) for rank in range(1, k + 1))

    def analyze_ambiguity(self, text, *, k):
        return _FakeAmbiguity(text)


def _write(path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def test_ingest_pages_flags_and_preserves_decision(tmp_path):
    source = tmp_path / "rows.jsonl"
    db = tmp_path / "review.sqlite"
    _write(
        source,
        [
            {"id": "a", "text": "東京", "candidates": [{"pron": "とうきょう"}]},
            {"id": "b", "text": "生物", "candidates": [{"pron": "せいぶつ"}, {"pron": "なまもの"}]},
            {"id": "c", "text": "未知", "confidence": 0.2},
        ],
    )
    with ReviewIndex.ingest(source, db) as index:
        assert index.summary()["statuses"] == {
            "pending": 1,
            "approved": 0,
            "rejected": 0,
            "deferred": 2,
        }
        assert [row["id"] for row in index.page(status="pending")] == ["b"]
        index.set_status("b", "approved")
    with ReviewIndex.ingest(source, db) as index:
        assert index.page(status="approved")[0]["id"] == "b"
        assert index.page(offset=1, limit=1)[0]["id"] == "b"
        assert json.loads(index.page(status="approved")[0]["candidates"])[0]["pron"] == "せいぶつ"


def test_source_mismatch_is_rejected_and_replace_is_explicit(tmp_path):
    source = tmp_path / "rows.jsonl"
    db = tmp_path / "review.sqlite"
    _write(source, [{"id": "a", "text": "一"}])
    ReviewIndex.ingest(source, db).close()
    _write(source, [{"id": "a", "text": "二"}])
    with pytest.raises(ValueError, match="source differs"):
        ReviewIndex.ingest(source, db)
    with ReviewIndex.ingest(source, db, replace=True) as index:
        assert index.page()[0]["text"] == "二"


def test_replace_only_removes_a_valid_sidecar_and_no_resume_resets(tmp_path):
    source, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(source, [{"id": "a", "text": "一"}])
    with ReviewIndex.ingest(source, db) as index:
        index.set_status("a", "approved")
    _write(source, [{"id": "b", "text": "二"}])
    with ReviewIndex.ingest(source, db, resume=False) as index:
        assert [row["id"] for row in index.page()] == ["b"]
    source.write_bytes(b"not a sidecar")
    with pytest.raises(ValueError, match="different files"):
        ReviewIndex.ingest(source, source, replace=True)
    other = tmp_path / "other.sqlite"
    with sqlite3.connect(other) as connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
    with pytest.raises(ValueError, match=r"invalid SQLite|non-pymecari"):
        ReviewIndex.ingest(source, other, replace=True)


def test_k_is_validated_before_processing(tmp_path):
    source, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(source, [{"id": "a", "text": "一"}])
    with pytest.raises(ValueError, match="1 through 64"):
        ReviewIndex.ingest(source, db, k=0)
    with ReviewIndex.ingest(source, db) as index:
        assert index.summary()["records"] == 1
    with pytest.raises(ValueError, match="1 through 64"):
        ReviewIndex.ingest(source, db, k=101, replace=True)
    with ReviewIndex(db) as index:
        assert index.summary()["records"] == 1


def test_export_is_new_file_and_streams_all_rows(tmp_path):
    source, db, exported = (
        tmp_path / name for name in ("rows.jsonl", "review.sqlite", "pending.jsonl")
    )
    _write(source, [{"id": str(i), "text": str(i), "ambiguity": ["x"]} for i in range(10001)])
    with ReviewIndex.ingest(source, db) as index:
        assert index.export(exported) == 10001
    assert sum(1 for _ in exported.open(encoding="utf-8")) == 10001
    with ReviewIndex(db) as index, pytest.raises(FileExistsError):
        index.export(exported)


def test_duplicate_or_missing_ids_fail(tmp_path):
    source = tmp_path / "rows.jsonl"
    db = tmp_path / "review.sqlite"
    _write(source, [{"id": "a", "text": "一"}, {"id": "a", "text": "二"}])
    with pytest.raises(ValueError, match="duplicate"):
        ReviewIndex.ingest(source, db)


def test_analyzer_produces_scored_sidecar_and_resume_fingerprints(tmp_path):
    source, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(source, [{"id": "a", "text": "東京"}])
    with ReviewIndex.ingest(source, db, analyzer=_FakeAnalyzer(), k=3) as index:
        row = index.page()[0]
        assert row["status"] == "pending"
        assert json.loads(row["candidates"])[2]["score"] == -3
        assert json.loads(row["ambiguity"])["spans"][0]["start"] == 0
        assert index.get_meta("model_fingerprint")
        assert index.get_meta("config_fingerprint")
    with pytest.raises(ValueError, match="config differs"):
        ReviewIndex.ingest(source, db, analyzer=_FakeAnalyzer(), k=4)


def test_identical_model_in_moved_cache_resumes_but_changed_hash_fails(tmp_path):
    src, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(src, [{"id": "a", "text": "東京"}])
    analyzer = _FakeAnalyzer()
    for path in ("old", "new"):
        analyzer.model_info = ModelInfo("prons", "release", "a" * 64, path, "prons", False)
        with ReviewIndex.ingest(src, db, analyzer=analyzer):
            pass
    analyzer.model_info = ModelInfo("prons", "release", "b" * 64, "new", "prons", False)
    with pytest.raises(ValueError, match="model"):
        ReviewIndex.ingest(src, db, analyzer=analyzer)


def test_resume_skips_successful_inference_and_rejects_changed_columns(tmp_path):
    src, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(src, [{"id": "a", "text": "東京", "other": "神戸"}])

    class Counting(_FakeAnalyzer):
        calls = 0

        def analyze_nbest(self, text, *, k):
            self.calls += 1
            return super().analyze_nbest(text, k=k)

    engine = Counting()
    for _ in range(2):
        ReviewIndex.ingest(src, db, analyzer=engine).close()
    assert engine.calls == 1
    with pytest.raises(ValueError, match="config differs"):
        ReviewIndex.ingest(src, db, text_field="other", analyzer=engine)
    assert engine.calls == 1


def test_resume_rechecks_custom_model_contents(tmp_path):
    src, db = tmp_path / "rows.jsonl", tmp_path / "review.sqlite"
    _write(src, [{"id": "a", "text": "東京"}])
    model = tmp_path / "custom.bin"
    model.write_bytes(b"first")
    engine = _FakeAnalyzer()
    engine.model_info = ModelInfo("custom", "custom", None, str(model), "prons", False)
    ReviewIndex.ingest(src, db, analyzer=engine).close()
    model.write_bytes(b"other")
    with pytest.raises(ValueError, match="model"):
        ReviewIndex.ingest(src, db, analyzer=engine)
