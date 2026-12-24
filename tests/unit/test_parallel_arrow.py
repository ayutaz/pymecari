"""Columnar shard ordering, deterministic assembly, restart and spawn failures."""

from __future__ import annotations

import errno
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_cli_arrow import ALL_FIELDS, _sample_table

from pymecari import _arrow_io, _parallel, cli
from pymecari.errors import AnalysisError

pytestmark = pytest.mark.arrow


@pytest.fixture
def fake(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> Callable[..., list[str]]:
    def install(interrupt_at: str | None = None) -> list[str]:
        seen: list[str] = []

        def delay(text: str) -> None:
            if text == interrupt_at:
                raise KeyboardInterrupt
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            seen.append(text)

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)
        return seen

    return install


def _write(path: Path, fmt: str, n: int = 43) -> Path:
    pa = _arrow_io.pyarrow()
    table = _sample_table(pa, n)
    if fmt == "parquet":
        import pyarrow.parquet as pq

        pq.write_table(table, path, row_group_size=7)
    else:
        with pa.OSFile(str(path), "wb") as f, pa.ipc.new_file(f, table.schema) as writer:
            for batch in table.to_batches(max_chunksize=7):
                writer.write_batch(batch)
    return path


@pytest.mark.parametrize("workers", [None, "2"])
def test_oversized_text_never_reaches_analysis(
    tmp_path: Path, fake: Callable[..., list[str]], workers: str | None
) -> None:
    import pyarrow.parquet as pq

    seen = fake()
    src, out = tmp_path / "in.parquet", tmp_path / "out.parquet"
    pq.write_table(_arrow_io.pyarrow().table({"text": ["あ", "長" * 10000]}), src, row_group_size=1)
    assert (
        cli.main(
            [
                "preprocess",
                str(src),
                "-o",
                str(out),
                *(["--workers", workers] if workers else []),
                "--max-text-chars",
                "2",
                "--on-input-error",
                "skip",
                "--on-error",
                "record",
            ]
        )
        != 0
    )
    assert not any(len(text) > 2 for text in seen)
    assert not out.exists()


def _run(src: Path, out: Path, *args: str) -> int:
    return cli.main(
        [
            "preprocess",
            str(src),
            "-o",
            str(out),
            "--fields",
            ALL_FIELDS,
            "--on-input-error",
            "skip",
            "--on-error",
            "record",
            "--row-group-size",
            "11",
            "--batch-size",
            "3",
            "--checkpoint-every",
            "4",
            *args,
        ]
    )


@pytest.mark.parametrize("in_fmt", ["parquet", "arrow"])
@pytest.mark.parametrize("out_fmt", ["parquet", "arrow", "jsonl", "csv"])
@pytest.mark.parametrize("workers", [1, 2, 4, 8, 16])
def test_columnar_workers_match_single_bytes(
    tmp_path: Path, fake: Callable[..., list[str]], in_fmt: str, out_fmt: str, workers: int
) -> None:
    fake()
    src = _write(tmp_path / f"in.{in_fmt}", in_fmt)
    single = tmp_path / f"single.{out_fmt}"
    parallel = tmp_path / f"parallel.{out_fmt}"
    assert _run(src, single) == 0
    assert _run(src, parallel, "--workers", str(workers)) == 0
    assert parallel.read_bytes() == single.read_bytes()
    assert not _parallel.parts_dir(parallel).exists()
    meta = json.loads(cli._meta_path(parallel).read_text("utf-8"))
    assert meta["records"] == 42
    assert meta["input_errors"] == meta["errors"] == 1
    assert meta["parallel"]["range_unit"] == "rows"


@pytest.mark.parametrize("fmt", ["parquet", "arrow"])
def test_resume_reuses_finished_shards_and_partial_checkpoint(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str
) -> None:
    src = _write(tmp_path / f"in.{fmt}", fmt)
    single, parallel = tmp_path / f"single.{fmt}", tmp_path / f"parallel.{fmt}"
    fake()
    assert _run(src, single) == 0
    fake("文17")
    assert _run(src, parallel, "--workers", "2") == 130
    assert not parallel.exists()
    parts = _parallel.parts_dir(parallel)
    manifest = json.loads((parts / "manifest.json").read_text("utf-8"))
    assert manifest["range_unit"] == "rows"
    assert manifest["input_rows"] == 43
    assert manifest["shards"][0]["status"] == "done"
    # Committed streams are used directly; workers don't assemble duplicate outputs.
    assert not list(parts.glob(f"part-*.{fmt}"))
    seen = fake()
    assert _run(src, parallel, "--workers", "4", "--resume", "--keep-checkpoint") == 0
    assert "文0" not in seen
    assert "文14" not in seen
    assert parallel.read_bytes() == single.read_bytes()
    assert _run(src, parallel, "--workers", "auto", "--resume") == 0


@pytest.mark.parametrize("fmt", ["parquet", "arrow"])
def test_empty_input_writes_schema(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str
) -> None:
    fake()
    pa = _arrow_io.pyarrow()
    table = pa.table({"text": pa.array([], type=pa.string())})
    src = tmp_path / "in.arrow"
    with pa.OSFile(str(src), "wb") as f, pa.ipc.new_file(f, table.schema):
        pass
    single, parallel = tmp_path / f"single.{fmt}", tmp_path / f"parallel.{fmt}"
    assert _run(src, single) == 0
    assert _run(src, parallel, "--workers", "16") == 0
    assert single.read_bytes() == parallel.read_bytes()


def test_ipc_stream_is_refused_before_workers(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    pa = _arrow_io.pyarrow()
    table = pa.table({"text": ["東京"]})
    src = tmp_path / "in.arrows"
    with pa.OSFile(str(src), "wb") as f, pa.ipc.new_stream(f, table.schema) as writer:
        writer.write_table(table)
    assert _run(src, tmp_path / "out.parquet", "--workers", "2") == 2
    assert "not an IPC stream" in capsys.readouterr().err


def test_spawn_worker_crash_then_resume(
    tmp_path: Path, fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    src = _write(tmp_path / "in.parquet", "parquet")
    single, parallel = tmp_path / "single.parquet", tmp_path / "parallel.parquet"
    assert _run(src, single) == 0
    monkeypatch.setattr(_parallel, "_launcher", _parallel._ProcessHandle)
    monkeypatch.setattr(_parallel, "_ANALYZER_FACTORY", "_parallel_fake:make")
    monkeypatch.setenv("PYMECARI_FAKE_CRASH_AT", "文17")
    assert _run(src, parallel, "--workers", "2") == 1
    assert not parallel.exists()
    monkeypatch.delenv("PYMECARI_FAKE_CRASH_AT")
    assert _run(src, parallel, "--workers", "2", "--resume") == 0
    assert parallel.read_bytes() == single.read_bytes()


@pytest.mark.parametrize("damage", ["missing", "rows", "traversal"])
def test_damaged_committed_parts_refused(
    tmp_path: Path, fake: Callable[..., list[str]], damage: str
) -> None:
    src = _write(tmp_path / "in.parquet", "parquet")
    out = tmp_path / "out.parquet"
    fake("文17")
    assert _run(src, out, "--workers", "2") == 130
    parts = _parallel.parts_dir(out)
    checkpoint = parts / "part-00000.parquet.ckpt.json"
    data = json.loads(checkpoint.read_text("utf-8"))
    part = data["parts"][0]
    if damage == "missing":
        (parts / "part-00000.parquet.parts" / part["file"]).unlink()
    elif damage == "rows":
        part["rows"] += 1
    else:
        part["file"] = "../outside.arrows"
    checkpoint.write_text(json.dumps(data), "utf-8")
    fake()
    assert _run(src, out, "--workers", "2", "--resume") == 2
    assert not out.exists()


def test_foreign_file_in_worker_staging_is_preserved(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    fake()
    src = _write(tmp_path / "in.parquet", "parquet")
    out = tmp_path / "out.parquet"
    assert _run(src, out, "--workers", "2", "--keep-checkpoint") == 0
    note = _parallel.parts_dir(out) / "part-00000.parquet.parts" / "notes.txt"
    note.write_text("keep me", "utf-8")
    assert _run(src, out, "--workers", "2", "--overwrite") == 2
    assert note.read_text("utf-8") == "keep me"


def test_resume_accepts_same_requested_shards_when_fewer_boundaries_exist(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    src = _write(tmp_path / "in.parquet", "parquet")
    out, reference = tmp_path / "out.parquet", tmp_path / "reference.parquet"
    fake()
    assert _run(src, reference) == 0
    fake("文17")
    assert _run(src, out, "--workers", "2", "--shards", "100") == 130
    fake()
    assert _run(src, out, "--workers", "2", "--shards", "100", "--resume") == 0
    assert out.read_bytes() == reference.read_bytes()


def test_assembly_io_failure_keeps_previous_output_and_finished_shards(
    tmp_path: Path, fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    src = _write(tmp_path / "in.parquet", "parquet")
    out = tmp_path / "out.parquet"
    out.write_bytes(b"previous output")
    real = _arrow_io.ArrowSink.assemble

    def disk_full(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "no space")

    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", disk_full)
    assert _run(src, out, "--workers", "2", "--overwrite") == 1
    assert out.read_bytes() == b"previous output"
    seen = fake()
    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", real)
    assert _run(src, out, "--workers", "2", "--resume") == 0
    assert seen == []  # all work is already committed, only assembly runs again
    assert out.read_bytes() != b"previous output"


def test_temporary_output_cannot_alias_input(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    fake()
    out = tmp_path / "out.parquet"
    src = _write(tmp_path / "out.parquet.tmp", "parquet")
    original = src.read_bytes()
    assert _run(src, out, "--format", "parquet", "--workers", "2") == 2
    assert src.read_bytes() == original


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink test")
@pytest.mark.parametrize("parallel", [False, True])
def test_linked_staging_cannot_delete_or_write_other_directory(
    tmp_path: Path, fake: Callable[..., list[str]], parallel: bool
) -> None:
    fake()
    src = _write(tmp_path / "in.parquet", "parquet")
    out = tmp_path / "out.parquet"
    other = tmp_path / "other"
    other.mkdir()
    saved = other / "part-000000.arrows"
    saved.write_bytes(b"must survive")
    _parallel.parts_dir(out).symlink_to(other, target_is_directory=True)
    args = ["--workers", "2"] if parallel else []
    assert _run(src, out, "--overwrite", *args) in (1, 2)
    assert saved.read_bytes() == b"must survive"
    assert not out.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows junction test")
def test_windows_junction_staging_is_refused(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    fake()
    src = _write(tmp_path / "in.parquet", "parquet")
    out = tmp_path / "out.parquet"
    other = tmp_path / "other"
    other.mkdir()
    saved = other / "part-000000.arrows"
    saved.write_bytes(b"must survive")
    link = _parallel.parts_dir(out)
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(other)], capture_output=True, check=False
    )
    assert result.returncode == 0
    assert _arrow_io._is_link(link)
    assert _run(src, out, "--workers", "2", "--overwrite") == 2
    assert saved.read_bytes() == b"must survive"
    assert _run(src, out, "--overwrite") == 1
    assert saved.read_bytes() == b"must survive"
