"""The distribution probe must reject incomplete evidence even on a clean exit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.ci import check_worker_matrix as probe


@pytest.mark.parametrize(
    "args",
    [
        ["--formats", ""],
        ["--formats", "missing"],
        ["--outputs", "bad"],
        ["--workers", "0"],
        ["--workers", "2,2"],
        ["--ipc-repetitions", "-1"],
    ],
)
def test_invalid_selection(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        probe.main(args)


def test_missing_comparisons_are_not_successful(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "_matrix", lambda *_: 249)
    report = tmp_path / "report.json"
    assert probe.main(["--no-recovery", "--ipc-repetitions", "0", "--report", str(report)]) == 1
    result = json.loads(report.read_bytes())
    assert len(result["inputs"]) == 10
    assert len(result["outputs"]) == 5
    assert result["workers"] == [1, 2, 4, 8]
    assert result["checks"] == {
        "matrix": "failed",
        "recovery": "skipped",
        "ipc_arrow_arrow": "skipped",
    }


def test_existing_output_is_preserved(tmp_path: Path) -> None:
    original = tmp_path / "recovery-input.jsonl"
    original.write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit, match="must be empty"):
        probe.main(["--output-dir", str(tmp_path)])
    assert original.read_text(encoding="utf-8") == "keep"
