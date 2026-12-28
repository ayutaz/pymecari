"""Exercise distinct native model ownership paths in fresh, timeout-bounded interpreters."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest


@pytest.mark.model("prons")
@pytest.mark.parametrize("mapping", ["0", "1"])
def test_native_buffer_lifetime_in_child(mapping: str) -> None:
    """A rejected buffer must release its view and leave the next engine usable."""
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", _PROBE],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=90,
        env=dict(os.environ, PYMECARI_MMAP=mapping, PYMECARI_OFFLINE="1"),
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "released"


_PROBE = r"""
import ctypes
import mmap
import os
from pymecari import Analyzer, _native, models
from pymecari.errors import ModelLoadError

path = models.ensure_model("prons", offline=True)
text = "東京の23区"
with Analyzer("prons", offline=True) as analyzer:
    expected = analyzer.analyze(text).pron

mapped = os.environ["PYMECARI_MMAP"] == "1"
with path.open("rb") as stream:
    data = (mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_COPY)
            if mapped else bytearray(stream.read()))
    try:
        for size in (1, 8, 64):
            with memoryview(data)[:size] as truncated:
                try:
                    engine = _native.NativeEngine(truncated, no_copy=mapped)
                except ModelLoadError:
                    pass
                else:
                    engine.close()
                    raise AssertionError("truncated model accepted")

        storage = bytearray(len(data)+16)
        offset = (1 - ctypes.addressof(ctypes.c_char.from_buffer(storage))) % 16
        with memoryview(storage)[offset:offset+len(data)] as shifted:
            shifted[:] = data
            engine = _native.NativeEngine(shifted, no_copy=True)
            try:
                assert engine.analyze_raw(text, _native.OUTPUT_PRON).decode() == expected
            finally:
                engine.close()
        storage.clear()
    finally:
        if mapped:
            data.close()
        else:
            data.clear()
print("released")
"""
