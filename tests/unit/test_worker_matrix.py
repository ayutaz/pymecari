"""The distribution probe must reject incomplete evidence even on a clean exit."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from threading import Barrier

import pytest
from scripts.ci import check_worker_matrix as probe


@pytest.mark.parametrize(
    "args",
    [
        ["--formats", ""],
        ["--formats", "missing"],
        ["--outputs", "bad"],
        ["--workers", "0"],
        ["--jobs", "0"],
        ["--jobs", "3"],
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
    assert set(result["phase_durations_seconds"]) == {"matrix", "recovery", "ipc"}
    assert all(value >= 0 for value in result["phase_durations_seconds"].values())


def test_existing_output_is_preserved(tmp_path: Path) -> None:
    original = tmp_path / "recovery-input.jsonl"
    original.write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit, match="must be empty"):
        probe.main(["--output-dir", str(tmp_path)])
    assert original.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("mismatch", [False, True])
def test_parallel_formats_preserve_comparisons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, mismatch: bool
) -> None:
    both_started = Barrier(2)

    def run(command: list[str], _env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        dest = Path(command[command.index("-o") + 1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if "--workers" not in command:
            both_started.wait(timeout=10)
        different = mismatch and dest.name.endswith(".txt.2.jsonl")
        dest.write_bytes(b"other" if different else b"reference")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(probe, "_run", run)
    report = tmp_path / "report.json"
    status = probe.main(
        [
            "--jobs",
            "2",
            "--formats",
            "txt,jsonl",
            "--outputs",
            "jsonl",
            "--workers",
            "1,2",
            "--no-recovery",
            "--ipc-repetitions",
            "0",
            "--report",
            str(report),
        ]
    )
    data = json.loads(report.read_bytes())
    assert status == int(mismatch)
    assert data["matrix_cases"] == 6
    assert data["checks"]["matrix"] == ("failed" if mismatch else "passed")
