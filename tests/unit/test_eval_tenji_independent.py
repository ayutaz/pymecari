from __future__ import annotations

import json

from benchmarks import eval_tenji_independent as bench


def test_fixture_hash_is_pinned(tmp_path) -> None:
    fixture = tmp_path / "harness.json"
    fixture.write_text('[{"input":"a","output":"x"}]', encoding="utf-8")
    assert bench._records(fixture) == [{"input": "a", "output": "x"}]
    assert bench._normalize_blanks("a\u2800b") == "a b"


def test_evaluate_reports_semantics_without_claiming_quality(monkeypatch, tmp_path) -> None:
    fixture = tmp_path / "harness.json"
    fixture.write_text(
        json.dumps(
            [
                {"input": "ア", "output": "braille"},
                {"input": "a", "output": "x"},
                {"input": "ア ア", "output": "a b"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    class Result:
        def __init__(self, output: str) -> None:
            self.output = output

    values = {"ア": "braille", "a": "different", "ア ア": "a\u2800b"}
    monkeypatch.setattr(bench, "kana_to_tenji", lambda text: Result(values[text]))
    result = bench.evaluate(fixture)
    assert result["records"] == 3
    assert result["exact_matches"] == 1
    assert result["blank_normalized_matches"] == 1
    assert result["mismatches"] == 2
    assert result["mismatch_categories"] == {"latin_or_url_rules": 1, "spacing": 1}
    assert "compatibility signal" in result["interpretation"]
