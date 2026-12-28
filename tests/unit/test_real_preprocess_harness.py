from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.arrow


def _load():
    pytest.importorskip("pyarrow")
    pytest.importorskip("psutil")
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "verify_real_preprocess.py"
    spec = importlib.util.spec_from_file_location("preprocess_harness_under_test", path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_run_is_preserved(tmp_path):
    module = _load()
    output = tmp_path / "results"
    output.mkdir()
    sentinel = output / "resumed.parquet"
    sentinel.write_bytes(b"previous result")
    parts = output / "resumed.parquet.parts"
    parts.mkdir()
    shard = parts / "owned-by-someone-else"
    shard.write_bytes(b"keep")
    with pytest.raises(ValueError, match="empty"):
        module.prepare_output_dir(output)
    assert sentinel.read_bytes() == b"previous result"
    assert shard.read_bytes() == b"keep"


def test_fresh_output_directory_is_claimed_once(tmp_path):
    module = _load()
    output = tmp_path / "results"
    module.prepare_output_dir(output)
    assert (output / "harness-owner.json").is_file()
    with pytest.raises(ValueError, match="empty"):
        module.prepare_output_dir(output)
