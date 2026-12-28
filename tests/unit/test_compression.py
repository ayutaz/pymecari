from __future__ import annotations

import io
import lzma
from pathlib import Path

import pytest

from pymecari import _compression, cli


def test_xz_reader_handles_concatenated_streams() -> None:
    payload = lzma.compress(b"first\n") + lzma.compress(b"second\n")
    reader = _compression.open_xz(io.BytesIO(payload))
    assert reader.read() == b"first\nsecond\n"
    reader.close()


def test_xz_reader_rejects_truncated_input() -> None:
    reader = _compression.open_xz(io.BytesIO(lzma.compress(b"payload")[:-3]))
    with pytest.raises(lzma.LZMAError, match="truncated"):
        reader.read()


def test_xz_reader_rejects_trailing_garbage() -> None:
    reader = _compression.open_xz(io.BytesIO(lzma.compress(b"payload") + b"garbage"))
    with pytest.raises(lzma.LZMAError):
        reader.read()


def test_xz_reader_output_limit() -> None:
    reader = _compression.open_xz(io.BytesIO(lzma.compress(b"payload")), memlimit=1 << 20)
    with pytest.raises(lzma.LZMAError):
        reader.read()
    limited = _compression.XZReader(io.BytesIO(lzma.compress(b"payload")), max_output_bytes=3)
    with pytest.raises(lzma.LZMAError, match="output limit"):
        limited.read()
    reader.close()


def test_cli_detects_xz_and_explicit_compression(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl.xz"
    path.write_bytes(lzma.compress('{"text":"東京"}\n'.encode()))
    assert cli._detect_compression(path, "auto") == "xz"
    assert cli._detect_compression(path, "xz") == "xz"


def test_xz_drains_buffered_output_after_physical_eof() -> None:
    data = b"hello\n" * 50000
    blob = lzma.compress(data) + bytes(4) + lzma.compress(data) + bytes(8)
    with _compression.open_xz(io.BytesIO(blob)) as reader:
        assert b"".join(iter(lambda: reader.read(997), b"")) == data * 2
    with _compression.open_xz(io.BytesIO(blob[:-1])) as reader, pytest.raises(lzma.LZMAError):
        reader.read()
