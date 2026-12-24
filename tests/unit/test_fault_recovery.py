"""Focused staged-input fault and recovery acceptance tests."""

from __future__ import annotations

import errno
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import _arrow_io, _parallel, cli
from pymecari.errors import AnalysisError

INTERRUPTED = 130
USAGE_ERROR = 2


@pytest.fixture
def fake(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> Callable[[str | None], None]:
    def install(interrupt_at: str | None = None) -> None:
        def delay(text: str) -> None:
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            if interrupt_at is not None and text == interrupt_at:
                raise KeyboardInterrupt

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)

    return install


def _run(src: Path, out: Path, *extra: str) -> int:
    return cli.main(
        [
            "preprocess",
            str(src),
            "-o",
            str(out),
            "--batch-size",
            "3",
            "--checkpoint-every",
            "2",
            *extra,
        ]
    )


def _write_text(path: Path, count: int = 36) -> None:
    path.write_text("".join(f"文{i}\n" for i in range(count)), encoding="utf-8")


def _crashed(_: Any) -> Any:
    class Crashed:
        def waitables(self) -> list[Any]:
            return []

        def drain(self) -> list[tuple[Any, ...]]:
            return []

        def exitcode(self) -> int:
            return -9

        def stop(self, signum: int) -> None:
            pass

        def kill(self) -> None:
            pass

        def join(self, timeout: float | None = None) -> None:
            pass

    return Crashed()


def test_repeated_interruptions_resume_to_uninterrupted_bytes(
    tmp_path: Path, fake: Callable[[str | None], None], capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "in.txt"
    _write_text(src)
    fake(None)
    clean = tmp_path / "clean.jsonl"
    assert _run(src, clean) == 0

    out = tmp_path / "resumed.jsonl"
    fake("文11")
    assert _run(src, out, "--workers", "2") == INTERRUPTED
    # Stop the same unfinished shard a second time.
    fake("文15")
    capsys.readouterr()
    assert _run(src, out, "--workers", "2", "--resume") == INTERRUPTED
    fake(None)
    capsys.readouterr()
    assert _run(src, out, "--workers", "2", "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_worker_crash_keeps_checkpoint_and_resume_is_complete(
    tmp_path: Path,
    fake: Callable[[str | None], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = tmp_path / "in.txt"
    _write_text(src)
    fake(None)
    clean = tmp_path / "clean.jsonl"
    assert _run(src, clean) == 0
    out = tmp_path / "crash.jsonl"

    def launcher(job: Any) -> Any:
        return _crashed(job) if job.shard.index == 1 else _parallel._InlineHandle(job)

    monkeypatch.setattr(_parallel, "_launcher", launcher)
    assert _run(src, out, "--workers", "3") == 1
    assert "killed" in capsys.readouterr().err
    manifest = json.loads((_parallel.parts_dir(out) / "manifest.json").read_text("utf-8"))
    assert manifest["state"] == "failed"
    fake(None)
    assert _run(src, out, "--workers", "3", "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


@pytest.mark.arrow
def test_disk_full_does_not_replace_output_and_resume_assembles(
    tmp_path: Path,
    fake: Callable[[str | None], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = tmp_path / "in.txt"
    _write_text(src, 12)
    fake(None)
    clean = tmp_path / "clean.parquet"
    assert _run(src, clean) == 0
    out = tmp_path / "out.parquet"
    out.write_bytes(b"old output")
    real = _arrow_io.ArrowSink.assemble

    def no_space(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", no_space)
    assert _run(src, out, "--workers", "2", "--overwrite") == 1
    assert out.read_bytes() == b"old output"
    assert "No space left" in capsys.readouterr().err
    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", real)
    assert _run(src, out, "--workers", "2", "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_replaced_secondary_source_is_rejected_by_resume_identity(
    tmp_path: Path, fake: Callable[[str | None], None], capsys: pytest.CaptureFixture[str]
) -> None:
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    _write_text(first, 8)
    second.write_text("追加0\n追加1\n追加2\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    fake("文6")
    assert _run(first, out, "--input-file", str(second), "--workers", "2") == INTERRUPTED
    second.write_text("置換0\n置換1\n", encoding="utf-8")
    fake(None)
    capsys.readouterr()
    assert (
        _run(first, out, "--input-file", str(second), "--workers", "2", "--resume") == USAGE_ERROR
    )
    assert "input.files" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.zstd
def test_zstd_multiple_inputs_stage_and_resume_without_reordering(
    tmp_path: Path, fake: Callable[[str | None], None], capsys: pytest.CaptureFixture[str]
) -> None:
    zstandard = pytest.importorskip("zstandard")
    compressor = zstandard.ZstdCompressor()
    first = tmp_path / "first.jsonl.zst"
    second = tmp_path / "second.jsonl.zst"
    first.write_bytes(compressor.compress('{"text":"文0"}\n{"text":"文1"}\n'.encode()))
    second.write_bytes(compressor.compress('{"text":"文2"}\n{"text":"文3"}\n'.encode()))
    fake(None)
    clean = tmp_path / "clean.jsonl"
    assert _run(first, clean) == 0
    out = tmp_path / "out.jsonl"
    fake("文2")
    assert _run(first, out, "--input-file", str(second), "--workers", "2") == INTERRUPTED
    fake(None)
    capsys.readouterr()
    assert _run(first, out, "--input-file", str(second), "--workers", "2", "--resume") == 0
    rows = [json.loads(line)["text"] for line in out.read_text("utf-8").splitlines()]
    assert rows == ["文0", "文1", "文2", "文3"]


@pytest.mark.arrow
def test_arrow_ipc_stream_resume_matches_single_process(
    tmp_path: Path, fake: Callable[[str | None], None], capsys: pytest.CaptureFixture[str]
) -> None:
    import pyarrow as pa

    src = tmp_path / "input.arrows"
    table = pa.table({"text": [f"文{i}" for i in range(12)], "nullable": [None, 1] * 6})
    with pa.OSFile(str(src), "wb") as stream, pa.ipc.new_stream(stream, table.schema) as writer:
        for batch in table.to_batches(max_chunksize=3):
            writer.write_batch(batch)
    fake(None)
    clean = tmp_path / "clean.parquet"
    assert _run(src, clean) == 0
    out = tmp_path / "resumed.parquet"
    fake("文7")
    assert _run(src, out, "--workers", "2") == INTERRUPTED
    fake(None)
    capsys.readouterr()
    assert _run(src, out, "--workers", "2", "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()
    assert not list(tmp_path.glob("pymecari-workers-*"))
