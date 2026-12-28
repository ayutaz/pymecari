"""``preprocess --resume`` seeks to the checkpoint's input offset (fake engine)."""

from __future__ import annotations

import gzip
import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import _parallel, cli
from pymecari.errors import AnalysisError


@pytest.fixture
def fake(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> Callable[..., list[str]]:
    """Fake analyzer; ``install(interrupt_at=...)`` returns the texts it analyzes."""

    def install(*, interrupt_at: str | None = None) -> list[str]:
        seen: list[str] = []

        def delay(text: str) -> None:
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            if interrupt_at is not None and text == interrupt_at:
                raise KeyboardInterrupt
            seen.append(text)

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)
        return seen

    return install


N = 40
#: The text the interrupted runs stop at (records before it are checkpointed).
STOP = "文29"


def _texts() -> list[str]:
    return [f"文{i}" if i % 6 else f"文{i}、あ" for i in range(N)]


def _write(tmp_path: Path, fmt: str) -> Path:
    texts = _texts()
    src = tmp_path / f"in.{fmt}"
    if fmt == "txt":
        data = "\r\n".join(texts[:10]) + "\r\n" + "\n".join(texts[10:]) + "\n"
        src.write_bytes(data.encode())
    elif fmt == "jsonl":
        lines = [json.dumps({"id": i, "text": t}, ensure_ascii=False) for i, t in enumerate(texts)]
        lines.insert(3, "")
        src.write_bytes("\n".join(lines).encode())  # no trailing newline
    elif fmt == "csv":
        rows = ['id,"text"']
        for i, t in enumerate(texts):
            rows.append(f'{i},"{t}\r\n2行目"' if i % 5 == 0 else f"{i},{t}")
        src.write_bytes(("\r\n".join(rows) + "\r\n").encode())
    else:
        body = "".join(f"{t}\t{i}\n" for i, t in enumerate(texts))
        src.write_bytes(("text\tid\n" + body).encode())
    return src


def _run(src: Path, out: Path, *extra: str) -> int:
    argv = ["preprocess", str(src), "-o", str(out), "--batch-size", "3", "--checkpoint-every", "2"]
    return cli.main([*argv, "--fields", "pron,moras", *extra])


def _clean(src: Path, tmp_path: Path, *extra: str) -> bytes:
    out = tmp_path / f"clean-{len(list(tmp_path.iterdir()))}{src.suffix}"
    assert _run(src, out, *extra) == 0
    return out.read_bytes()


def _header_end(src: Path) -> int:
    if src.suffix not in (".csv", ".tsv"):
        return 0
    with open(src, "rb") as f:
        return cli._csv_header_end(f, "," if src.suffix == ".csv" else "\t")


def _scramble(src: Path, start: int, end: int) -> None:
    """Overwrite ``src[start:end]`` with invalid bytes, keeping its size and mtime."""
    st = src.stat()
    data = src.read_bytes()
    assert 0 <= start < end <= len(data)
    src.write_bytes(data[:start] + b"\xff" * (end - start) + data[end:])
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))


@pytest.mark.parametrize("fmt", ["txt", "jsonl", "csv", "tsv"])
def test_resume_verifies_content_without_reanalyzing_the_prefix(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str
) -> None:
    fake()
    src = _write(tmp_path, fmt)
    expected = _clean(src, tmp_path)
    out = tmp_path / f"out.{fmt}"
    fake(interrupt_at=STOP)
    assert _run(src, out) == 130
    ckpt = json.loads(cli._checkpoint_path(out).read_text(encoding="utf-8"))
    offset, lines = ckpt["input_offset"], ckpt["input_lines"]
    assert 0 < offset < src.stat().st_size
    assert lines >= ckpt["records"] > 0
    st = src.stat()
    original = src.read_bytes()
    previous = out.read_bytes() if out.exists() else None
    _scramble(src, _header_end(src), offset)
    seen = fake()
    assert _run(src, out, "--resume") == 2
    assert not seen
    assert (out.read_bytes() if out.exists() else None) == previous
    src.write_bytes(original)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert _run(src, out, "--resume") == 0
    assert out.read_bytes() == expected
    assert "文0" not in seen
    assert STOP in seen


@pytest.mark.parametrize("fmt", ["txt", "csv"])
def test_checkpoint_without_offset_is_replayed(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str
) -> None:
    """Checkpoints of earlier 0.3.0 development builds have no input offset."""
    fake()
    src = _write(tmp_path, fmt)
    expected = _clean(src, tmp_path)
    out = tmp_path / f"out.{fmt}"
    fake(interrupt_at=STOP)
    assert _run(src, out) == 130
    path = cli._checkpoint_path(out)
    ckpt = json.loads(path.read_text(encoding="utf-8"))
    del ckpt["input_offset"], ckpt["input_lines"]
    path.write_text(json.dumps(ckpt), encoding="utf-8")
    fake()
    assert _run(src, out, "--resume") == 0
    assert out.read_bytes() == expected


def test_compressed_input_is_replayed(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    fake()
    plain = _write(tmp_path, "txt")
    src = tmp_path / "in.txt.gz"
    src.write_bytes(gzip.compress(plain.read_bytes(), mtime=0))
    expected = _clean(plain, tmp_path)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at=STOP)
    assert _run(src, out) == 130
    ckpt = json.loads(cli._checkpoint_path(out).read_text(encoding="utf-8"))
    assert "input_offset" not in ckpt
    fake()
    assert _run(src, out, "--resume") == 0
    assert out.read_bytes() == expected


def test_limit_then_resume_seeks(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    fake()
    src = _write(tmp_path, "jsonl")
    expected = _clean(src, tmp_path)
    out = tmp_path / "out.jsonl"
    assert _run(src, out, "--limit", "12", "--keep-checkpoint") == 0
    ckpt = json.loads(cli._checkpoint_path(out).read_text(encoding="utf-8"))
    st = src.stat()
    original = src.read_bytes()
    previous = out.read_bytes() if out.exists() else None
    _scramble(src, 0, ckpt["input_offset"])
    seen = fake()
    assert _run(src, out, "--resume") == 2
    assert not seen
    assert (out.read_bytes() if out.exists() else None) == previous
    src.write_bytes(original)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert _run(src, out, "--resume") == 0
    assert out.read_bytes() == expected
    assert "文11" not in seen


@pytest.mark.parametrize("fmt", ["jsonl", "csv"])
def test_line_numbers_after_a_seek(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    src = tmp_path / f"in.{fmt}"
    if fmt == "jsonl":
        lines = [json.dumps({"text": f"文{i}"}, ensure_ascii=False) for i in range(N)]
        lines.insert(35, "{broken")  # line 36
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        where = "(line 36): invalid JSON"
    else:
        rows = ["id,text"] + [f'{i},"文{i}\n続き"' if i == 3 else f"{i},文{i}" for i in range(N)]
        rows.insert(35, "x,y,z")  # line 37 (row 3 spans two lines)
        src.write_text("\n".join(rows) + "\n", encoding="utf-8")
        where = "(line 37): 3 columns"
    fake()
    expected = _clean(src, tmp_path, "--on-input-error", "skip")
    assert where in capsys.readouterr().err
    out = tmp_path / f"out.{fmt}"
    fake(interrupt_at=STOP)
    assert _run(src, out, "--on-input-error", "skip") == 130
    capsys.readouterr()
    fake()
    assert _run(src, out, "--on-input-error", "skip", "--resume") == 0
    assert where in capsys.readouterr().err
    assert out.read_bytes() == expected


@pytest.mark.parametrize("fmt", ["txt", "csv"])
def test_worker_resume_seeks_in_its_shard(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str
) -> None:
    fake()
    src = _write(tmp_path, fmt)
    expected = _clean(src, tmp_path)
    out = tmp_path / f"out.{fmt}"
    fake(interrupt_at=STOP)
    assert _run(src, out, "--workers", "1", "--shards", "2") == 130
    parts = _parallel.parts_dir(out)
    manifest = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    stopped = next(s for s in manifest["shards"] if s["status"] == "stopped")
    ckpts = list(parts.glob("*.ckpt.json"))
    ckpt = next(
        c
        for c in (json.loads(p.read_text(encoding="utf-8")) for p in ckpts)
        if c["settings"]["input"]["shard"]["index"] == stopped["index"]
    )
    shard = ckpt["settings"]["input"]["shard"]
    skipped = ckpt["input_offset"] - shard["header_end"]
    assert skipped > 0
    st = src.stat()
    original = src.read_bytes()
    previous = out.read_bytes() if out.exists() else None
    _scramble(src, shard["start"], shard["start"] + skipped)
    seen = fake()
    assert _run(src, out, "--workers", "1", "--resume") == 2
    assert not seen
    assert (out.read_bytes() if out.exists() else None) == previous
    src.write_bytes(original)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert _run(src, out, "--workers", "1", "--resume") == 0
    assert out.read_bytes() == expected
    assert STOP in seen


def test_csv_lines_match_text_io_lines() -> None:
    data = b'a,"b\rc"\r\nd\re\n"f\r\n"\r\r\n\xff\n\rlast'
    text = io.TextIOWrapper(io.BytesIO(data), "utf-8", "surrogateescape", newline="")
    lines = cli._CsvLines(io.BytesIO(data))
    assert list(lines) == list(text)
    assert lines.offset == len(data)
