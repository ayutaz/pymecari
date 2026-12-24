"""CLI diagnostics command uses the explicit bounded Analyzer API."""

from __future__ import annotations

import json
from typing import Any

from pymecari import cli


def test_diagnostics_command_writes_json_lines(monkeypatch: Any, capsys: Any) -> None:
    calls: list[tuple[str, int]] = []

    class FakeAnalyzer:
        def __init__(self, *_: Any, **__: Any) -> None:
            pass

        def __enter__(self) -> FakeAnalyzer:
            return self

        def __exit__(self, *_: Any) -> None:
            pass

        def diagnostics(self, text: str, *, max_output_bytes: int = 0) -> dict[str, Any]:
            calls.append((text, max_output_bytes))
            return {
                "normalized_text": text,
                "has_normalization_changes": False,
                "sections": [],
            }

    monkeypatch.setattr(cli, "Analyzer", FakeAnalyzer)
    assert cli.main(["diagnostics", "東京", "京都", "--max-output-bytes", "4KiB"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["normalized_text"] for row in rows] == ["東京", "京都"]
    assert calls == [("東京", 4096), ("京都", 4096)]
