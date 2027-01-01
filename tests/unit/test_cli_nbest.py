"""CLI candidate commands keep their output JSONL contract."""

from __future__ import annotations

import json
from typing import Any

from pymecari import cli


def test_nbest_command_writes_json_lines(monkeypatch: Any, capsys: Any) -> None:
    class FakeCandidate:
        def to_dict(self) -> dict[str, Any]:
            return {"rank": 1, "pron": "とうきょう", "complete": True}

    class FakeAnalyzer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> FakeAnalyzer:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def analyze_nbest(self, text: str, *, k: int) -> tuple[FakeCandidate, ...]:
            assert text == "東京"
            assert k == 2
            return (FakeCandidate(),)

    monkeypatch.setattr(cli, "Analyzer", FakeAnalyzer)
    assert cli.main(["nbest", "東京", "-k", "2"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["text"] == "東京"
    assert output["candidates"][0]["pron"] == "とうきょう"


def test_ambiguity_command_writes_json_lines(monkeypatch: Any, capsys: Any) -> None:
    class FakeReport:
        def to_dict(self) -> dict[str, Any]:
            return {"text": "東京", "spans": [], "calibrated": False}

    class FakeAnalyzer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> FakeAnalyzer:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def analyze_ambiguity(self, text: str, *, k: int) -> FakeReport:
            assert text == "東京"
            assert k == 3
            return FakeReport()

    monkeypatch.setattr(cli, "Analyzer", FakeAnalyzer)
    assert cli.main(["ambiguity", "東京", "-k", "3"]) == 0
    assert json.loads(capsys.readouterr().out)["calibrated"] is False
