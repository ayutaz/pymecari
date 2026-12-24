"""Bounded streaming readers for optional compressed text inputs."""

from __future__ import annotations

import io
import lzma
from typing import IO


class XZReader(io.RawIOBase):
    """Streaming XZ reader with a decoder memory limit and concatenated frames.

    The output is produced in bounded chunks. ``max_output_bytes`` is optional
    because preprocessing may intentionally exceed a single-file size cap;
    decoder dictionary memory remains bounded by ``memlimit``.
    """

    def __init__(
        self,
        raw: IO[bytes],
        *,
        memlimit: int = 64 << 20,
        max_output_bytes: int | None = None,
    ) -> None:
        super().__init__()
        if memlimit <= 0:
            raise ValueError("memlimit must be positive")
        if max_output_bytes is not None and max_output_bytes < 0:
            raise ValueError("max_output_bytes must be non-negative or None")
        self._raw = raw
        self._memlimit = memlimit
        self._max_output = max_output_bytes
        self._decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=memlimit)
        self._pending = b""
        self._buffer = bytearray()
        self._total = 0
        self._eof = False
        self._closed = False

    def readable(self) -> bool:
        return True

    def _next_frame(self) -> None:
        # XZ stream padding consists of a multiple of four NUL bytes.
        data = self._decoder.unused_data
        padding = 0
        while True:
            if not data:
                data = self._raw.read(64 << 10)
                if not data:
                    self._eof = True
                    break
            rest = data.lstrip(b"\0")
            padding += len(data) - len(rest)
            if rest:
                self._pending = rest
                self._decoder = lzma.LZMADecompressor(
                    format=lzma.FORMAT_XZ, memlimit=self._memlimit
                )
                break
            data = b""
        if padding % 4:
            raise lzma.LZMAError("invalid XZ stream padding")

    def _fill(self, wanted: int) -> None:
        while not self._eof and len(self._buffer) < wanted:
            # Drain buffered compressed input before reading another chunk.
            # A small frame can expand to many output chunks after physical EOF.
            data = b""
            if self._decoder.needs_input:
                data, self._pending = self._pending or self._raw.read(64 << 10), b""
                if not data:
                    raise lzma.LZMAError("truncated XZ input")
            out = self._decoder.decompress(data, max_length=64 << 10)
            self._total += len(out)
            if self._max_output is not None and self._total > self._max_output:
                raise lzma.LZMAError("decompressed XZ input exceeds output limit")
            self._buffer.extend(out)
            if self._decoder.eof:
                self._next_frame()

    def read(self, size: int = -1) -> bytes:
        if self._closed:
            raise ValueError("I/O operation on closed XZReader")
        if size is None or size < 0:
            while not self._eof:
                self._fill(len(self._buffer) + (64 << 10))
            result = bytes(self._buffer)
            self._buffer.clear()
            return result
        if size == 0:
            return b""
        self._fill(size)
        result = bytes(self._buffer[:size])
        del self._buffer[:size]
        return result

    def readinto(self, buffer: memoryview[int]) -> int:  # type: ignore[override]
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def close(self) -> None:
        self._closed = True
        super().close()


def open_xz(raw: IO[bytes], *, memlimit: int = 64 << 20) -> io.BufferedReader:
    """Return a buffered bounded XZ stream; caller owns the raw stream."""

    return io.BufferedReader(XZReader(raw, memlimit=memlimit))
