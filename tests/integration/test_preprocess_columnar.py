"""Real native/spawn columnar output, including a killed parent's restart."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_preprocess_workers import _corpus, _preprocess

pytestmark = [pytest.mark.arrow, pytest.mark.model("prons_pitch")]


def _input(path: Path, n: int, fmt: str) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    lines = _corpus(n)[:n]
    table = pa.table(
        {
            "id": range(n),
            "text": lines,
            "tags": [None if i % 7 == 0 else ["ja", "text"] for i in range(n)],
        }
    )
    table = table.replace_schema_metadata({b"source": b"integration"})
    if fmt == "parquet":
        pq.write_table(table, path, row_group_size=100)
    else:
        with pa.OSFile(str(path), "wb") as f, pa.ipc.new_file(f, table.schema) as writer:
            writer.write_table(table, max_chunksize=100)


@pytest.mark.parametrize("fmt", ["parquet", "arrow"])
@pytest.mark.parametrize("out_fmt", ["parquet", "arrow"])
def test_native_columnar_workers_match_single(tmp_path: Path, fmt: str, out_fmt: str) -> None:
    src = tmp_path / f"in.{fmt}"
    _input(src, 301, fmt)
    single, parallel = tmp_path / f"single.{out_fmt}", tmp_path / f"parallel.{out_fmt}"
    common = ["--fields", "pron,accent,tokens", "-t", "1", "--row-group-size", "71"]
    r = _preprocess(str(src), "-o", str(single), *common)
    assert r.returncode == 0, r.stderr
    r = _preprocess(str(src), "-o", str(parallel), *common, "--workers", "2")
    assert r.returncode == 0, r.stderr
    assert single.read_bytes() == parallel.read_bytes()


def test_ipc_worker_counts(tmp_path: Path) -> None:
    """Cover the Windows IPC child path with enough batches to start eight workers."""
    src, reference = tmp_path / "in.arrow", tmp_path / "reference.arrow"
    _input(src, 801, "arrow")
    common = ["--fields", "pron,accent,tokens", "-t", "1", "--row-group-size", "71"]
    result = _preprocess(str(src), "-o", str(reference), *common)
    assert result.returncode == 0, result.stderr
    for workers in (1, 2, 4, 8):
        out = tmp_path / f"workers-{workers}.arrow"
        result = _preprocess(str(src), "-o", str(out), *common, "--workers", str(workers))
        assert result.returncode == 0, result.stderr
        assert out.read_bytes() == reference.read_bytes()


def test_native_spawn_text_limit(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    src, out = tmp_path / "in.parquet", tmp_path / "out.parquet"
    pq.write_table(pa.table({"text": ["東京", "長" * 10000]}), src, row_group_size=1)
    result = _preprocess(
        str(src),
        "-o",
        str(out),
        "--workers",
        "2",
        "--max-text-chars",
        "100",
        "--on-error",
        "record",
        "--on-input-error",
        "skip",
    )
    assert result.returncode != 0
    assert "--max-text-chars" in result.stderr
    assert not out.exists()


def test_native_columnar_parent_stop_and_resume(tmp_path: Path) -> None:
    from pymecari import _parallel

    src = tmp_path / "in.parquet"
    _input(src, 4000, "parquet")
    out, single = tmp_path / "out.parquet", tmp_path / "single.parquet"
    parts = _parallel.parts_dir(out)
    common = ["--fields", "pron,accent", "--batch-size", "32", "--checkpoint-every", "25"]
    cmd = [
        sys.executable,
        "-m",
        "pymecari",
        "preprocess",
        str(src),
        "-o",
        str(out),
        "--workers",
        "2",
        "-t",
        "1",
        *common,
    ]
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        deadline = time.monotonic() + 90
        while proc.poll() is None and time.monotonic() < deadline:
            if any(parts.glob("part-*.ckpt.json")):
                break
            time.sleep(0.05)
        assert proc.poll() is None, "run finished before interruption"
        if os.name == "posix":
            proc.send_signal(signal.SIGTERM)
        else:
            proc.terminate()
        _, err = proc.communicate(timeout=90)
        assert proc.returncode == (143 if os.name == "posix" else 1), err
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=30)
    assert not out.exists()
    deadline = time.monotonic() + 60
    while _parallel._busy_shard_locks(parts) and time.monotonic() < deadline:
        time.sleep(0.1)
    r = _preprocess(str(src), "-o", str(out), *common, "--workers", "4", "--resume", "-t", "1")
    assert r.returncode == 0, r.stderr
    r = _preprocess(str(src), "-o", str(single), *common, "-t", "4")
    assert r.returncode == 0, r.stderr
    assert single.read_bytes() == out.read_bytes()
    meta = json.loads(out.with_name(out.name + ".meta.json").read_text("utf-8"))
    assert meta["records"] == 4000
