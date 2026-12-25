"""Corpus comparisons must not use the capped list of diagnostic examples."""

import importlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.mark.parametrize("count", [0, 3, 400, 411])
def test_all_strict_mismatch_ids(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    # The benchmark imports its own datasets.py. Keep it separate from the
    # optional Hugging Face package used by the example tests.
    with patch.dict(sys.modules):
        sys.modules.pop("datasets", None)
        score = importlib.import_module("eval_accuracy").score
    refs = [{"id": str(i), "pron": "あ", "text": "あ"} for i in range(count + 1)]
    preds = {str(i): {"pron": "い"} for i in range(count)}
    preds[str(count)] = {"pron": "あ"}
    if count >= 2:
        del preds["0"]
        preds["1"] = {"error": "failed"}
    result = score(refs, preds, with_accent=False)
    assert result["prediction_errors"] == (2 if count >= 2 else 0)
    assert result["pron_strict"]["exact_count"] == 1
    assert result["pron_mismatch_ids"] == [str(i) for i in range(count)]
    assert [row["id"] for row in result["pron_mismatches"]] == [
        str(i) for i in range(min(count, 400))
    ]
