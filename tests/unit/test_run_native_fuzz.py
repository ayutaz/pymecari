from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_native_fuzz.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_native_fuzz_under_test", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_builds_in_dedicated_workspace_and_runs_same_target(tmp_path, monkeypatch):
    module = _load_script()
    prepare = Mock()
    monkeypatch.setattr(module.build_native, "prepare_workspace", prepare)
    monkeypatch.setattr(module.shutil, "which", lambda name: name)
    calls: list[tuple[list[str], Path, bool, dict[str, str] | None]] = []

    def fake_run(command, *, cwd, check, env=None):
        calls.append((command, cwd, check, env))
        return Mock(returncode=0)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    ws = tmp_path / "fuzz-workspace"
    corpus = tmp_path / "seed-corpus"
    corpus.mkdir()
    model = tmp_path / "verified-model.bin"
    model.write_bytes(b"model-seed")

    assert (
        module.main(
            [
                "--bazel",
                "bazelisk",
                "--ws-dir",
                str(ws),
                "--corpus",
                str(corpus),
                "--model",
                str(model),
                "--runs",
                "2",
            ]
        )
        == 0
    )

    prepare.assert_called_once_with(ws.resolve())
    assert len(calls) == 2
    assert all(cwd == ws.resolve() for _, cwd, _, _ in calls)
    assert calls[0][0][-1] == module.TARGET
    assert calls[1][0][calls[1][0].index(module.TARGET)] == module.TARGET
    assert calls[0][2] is True
    assert calls[1][2] is False
    assert "--copt=-fsanitize=address,undefined,fuzzer-no-link" in calls[0][0]
    assert "--linkopt=-fsanitize=address,undefined" in calls[1][0]
    assert "--linkopt=--driver-mode=g++" in calls[0][0]
    assert "--linkopt=--driver-mode=g++" in calls[1][0]
    assert str(corpus.resolve()) in calls[1][0]
    assert calls[1][3] is not None
    assert calls[1][3]["PYMECARI_FUZZ_MODEL"] == str(model.resolve())


def test_missing_corpus_is_rejected_before_workspace_creation(tmp_path, monkeypatch):
    module = _load_script()
    prepare = Mock()
    monkeypatch.setattr(module.build_native, "prepare_workspace", prepare)

    missing = tmp_path / "missing-corpus"
    with pytest.raises(SystemExit) as error:
        module.main(["--corpus", str(missing), "--ws-dir", str(tmp_path / "ws")])
    assert error.value.code == 2
    prepare.assert_not_called()


def test_model_digest_mismatch_is_rejected_before_workspace_creation(tmp_path, monkeypatch):
    module = _load_script()
    prepare = Mock()
    monkeypatch.setattr(module.build_native, "prepare_workspace", prepare)

    model = tmp_path / "model.bin"
    model.write_bytes(b"seed")
    with pytest.raises(SystemExit) as error:
        module.main(
            ["--model", str(model), "--model-sha256", "0" * 64, "--ws-dir", str(tmp_path / "ws")]
        )
    assert error.value.code == 2
    prepare.assert_not_called()


def test_digest_without_model_rejected(tmp_path, monkeypatch):
    module = _load_script()
    prepare = Mock()
    monkeypatch.setattr(module.build_native, "prepare_workspace", prepare)
    with pytest.raises(SystemExit) as error:
        module.main(["--model-sha256", "0" * 64, "--ws-dir", str(tmp_path / "ws")])
    assert error.value.code == 2
    prepare.assert_not_called()


def test_default_mode_does_not_inherit_fixed_model(tmp_path, monkeypatch):
    module = _load_script()
    monkeypatch.setenv("PYMECARI_FUZZ_MODEL", "stale.bin")
    monkeypatch.setattr(module.build_native, "prepare_workspace", Mock())
    run = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(module.subprocess, "run", run)
    assert module.main(["--ws-dir", str(tmp_path / "ws")]) == 0
    assert "PYMECARI_FUZZ_MODEL" not in run.call_args.kwargs["env"]
