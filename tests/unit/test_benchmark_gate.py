"""A shared runner reports timing; a dedicated gate can fail on measured regressions."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest


def _runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report_only: bool) -> Any:
    benchmark = Path(__file__).resolve().parents[2] / "benchmarks"
    monkeypatch.syspath_prepend(str(benchmark))
    spec = importlib.util.spec_from_file_location("ab_regress_test", benchmark / "ab_regress.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    wheels = [tmp_path / "baseline.whl", tmp_path / "candidate.whl"]
    for path in wheels:
        path.touch()
    monkeypatch.setattr(module, "make_venv", lambda root, wheel: root)

    def run_once(py: Path, *args: Any, **kwargs: Any) -> dict[str, Any]:
        seconds = 1.0 if py.name.endswith("baseline") else 2.0
        return {"single": seconds, "batch": seconds, "model_release": "same-model"}

    monkeypatch.setattr(module, "run_once", run_once)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ab_regress",
            "--baseline",
            str(wheels[0]),
            "--candidate",
            str(wheels[1]),
            "--rounds",
            "2",
            "--work-dir",
            str(tmp_path / "work"),
            "--out",
            str(tmp_path / "result.json"),
            *(["--report-only"] if report_only else []),
        ],
    )
    return module


def test_report_counts_only_sentences_used_by_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner(tmp_path, monkeypatch, True)
    source = tmp_path / "sentences.tsv"
    source.write_text("id\tcategory\ttext\n1\tx\t東京\n2\ty\t\n3\tz\t大阪\n", encoding="utf-8")
    monkeypatch.setattr(runner, "SENTENCES_TSV", source)
    assert runner.main() == 0
    result = json.loads((tmp_path / "result.json").read_text("utf-8"))
    assert result["settings"]["texts"] == 2
    assert (
        result["settings"]["input_sha256"]
        == hashlib.sha256((tmp_path / "work/texts.txt").read_bytes()).hexdigest()
    )
    for label in ("baseline", "candidate"):
        assert result["settings"][f"{label}_sha256"] == hashlib.sha256(b"").hexdigest()
    assert (tmp_path / "work/texts.txt").read_text("utf-8").splitlines() == ["東京", "大阪"]


@pytest.mark.parametrize(("report_only", "status"), [(True, 0), (False, 1)])
def test_timing_regression_is_recorded_in_both_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report_only: bool, status: int
) -> None:
    runner = _runner(tmp_path, monkeypatch, report_only)
    assert runner.main() == status
    result = json.loads((tmp_path / "result.json").read_text("utf-8"))
    assert result["regression"] is True
    assert result["settings"]["report_only"] is report_only
    assert result["verdict"]["batch"]["median_ratio"] == 2
    assert result["rounds"][0]["order"] == ["baseline", "candidate"]
    assert result["rounds"][1]["order"] == ["candidate", "baseline"]


def test_report_only_keeps_input_and_measurement_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner(tmp_path, monkeypatch, True)
    (tmp_path / "baseline.whl").unlink()
    assert runner.main() == 2
    (tmp_path / "baseline.whl").touch()

    def failed(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("measurement failed")

    monkeypatch.setattr(runner, "run_once", failed)
    with pytest.raises(RuntimeError, match="measurement failed"):
        runner.main()


@pytest.mark.parametrize("changed", ["model_sha256", "output_sha256"])
def test_shared_model_and_outputs_must_match_even_on_shared_runners(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changed: str,
) -> None:
    runner = _runner(tmp_path, monkeypatch, True)
    sys.argv.extend(["--model-path", str(tmp_path / "model.bin")])
    original = runner.run_once

    def run(py: Path, *args: Any, **kwargs: Any) -> dict[str, Any]:
        row = original(py, *args, **kwargs)
        row.update(model_sha256="same", output_sha256="same")
        if py.name.endswith("candidate"):
            row[changed] = "other"
        return row

    monkeypatch.setattr(runner, "run_once", run)
    with pytest.raises(ValueError, match=changed):
        runner.main()
