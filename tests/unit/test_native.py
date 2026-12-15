"""ctypes layer tested against a fake C library (no native build needed)."""

from __future__ import annotations

import ctypes
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pymecari import (
    AnalysisError,
    ModelLoadError,
    NativeLibraryError,
    PymecariError,
    _native,
)


class FakeLib:
    """Mimics mecari_capi: hands out real buffers and records mecari_free calls."""

    HANDLE = 0x1234

    def __init__(self) -> None:
        self.buffers: dict[int, Any] = {}
        self.freed: list[int] = []
        self.destroyed: list[int] = []
        self.create_status = 0
        self.analyze_status = 0
        self.analyze_gate: threading.Event | None = None
        self.analyze_started = threading.Event()
        self.lock = threading.Lock()

    def _alloc(self, data: bytes) -> int:
        buf = ctypes.create_string_buffer(data)
        addr = ctypes.addressof(buf)
        with self.lock:
            self.buffers[addr] = buf
        return addr

    def _out(self, ref: Any, data: bytes) -> None:
        ref._obj.value = self._alloc(data)

    # -- C functions -------------------------------------------------------
    def mecari_engine_create(self, data: bytes, n: int, max_bytes: int, out: Any, err: Any) -> int:
        assert n == len(data)
        if self.create_status:
            self._out(err, b"corrupted model")
            return self.create_status
        out._obj.value = self.HANDLE
        err._obj.value = None
        return 0

    def mecari_engine_destroy(self, handle: Any) -> None:
        self.destroyed.append(handle.value)

    def mecari_engine_info_json(self, h: Any, out: Any, n: Any, err: Any) -> int:
        data = b'{"has_pitch_accent":true,"pron_type":"prons","model_kind":"linear_accent"}'
        self._out(out, data)
        n._obj.value = len(data)
        return 0

    def mecari_engine_analyze_json(  # noqa: PLR0917 - mirrors the C signature
        self, h: Any, text: bytes, length: int, out: Any, n: Any, err: Any
    ) -> int:
        self.analyze_started.set()
        if self.analyze_gate is not None:
            assert self.analyze_gate.wait(5)
        if self.analyze_status:
            self._out(err, b"bad input")
            return self.analyze_status
        data = json.dumps({"echo": text[:length].decode("utf-8")}).encode()
        self._out(out, data)
        n._obj.value = len(data)
        return 0

    def mecari_free(self, ptr: Any) -> None:
        value = ptr.value if hasattr(ptr, "value") else ptr
        if value:
            self.freed.append(value)


@pytest.fixture
def fake_lib(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeLib]:
    lib = FakeLib()
    monkeypatch.setattr(_native, "load_library", lambda: lib)
    return lib


def test_engine_info_and_analyze_free_buffers(fake_lib: FakeLib) -> None:
    engine = _native.NativeEngine(b"model")
    assert engine.info()["pron_type"] == "prons"
    assert engine.analyze("東京") == {"echo": "東京"}
    assert engine.analyze("a\x00b") == {"echo": "a\x00b"}  # embedded NUL passes through
    assert sorted(fake_lib.freed) == sorted(fake_lib.buffers)  # every buffer freed
    engine.close()
    engine.close()
    assert fake_lib.destroyed == [FakeLib.HANDLE]
    with pytest.raises(PymecariError, match="closed"):
        engine.analyze("x")


def test_engine_create_error_maps_to_model_load_error(fake_lib: FakeLib) -> None:
    fake_lib.create_status = 3
    with pytest.raises(ModelLoadError, match=r"INVALID_ARGUMENT.*corrupted model") as info:
        _native.NativeEngine(b"junk")
    assert info.value.status == 3
    assert fake_lib.freed  # the error message buffer was released


def test_analyze_error_maps_to_analysis_error(fake_lib: FakeLib) -> None:
    engine = _native.NativeEngine(b"model")
    fake_lib.analyze_status = 3
    with pytest.raises(AnalysisError, match="bad input"):
        engine.analyze("x")
    engine.close()


def test_lone_surrogate_is_rejected(fake_lib: FakeLib) -> None:
    engine = _native.NativeEngine(b"model")
    with pytest.raises(AnalysisError):
        engine.analyze("a\ud800b")
    with pytest.raises(TypeError):
        engine.analyze(b"x")  # type: ignore[arg-type]
    engine.close()


def test_constructor_validation(fake_lib: FakeLib) -> None:
    with pytest.raises(TypeError):
        _native.NativeEngine("text")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="max_decompressed_bytes"):
        _native.NativeEngine(b"x", max_decompressed_bytes=-1)


def test_close_waits_for_in_flight_calls(fake_lib: FakeLib) -> None:
    engine = _native.NativeEngine(b"model")
    fake_lib.analyze_gate = threading.Event()
    result: list[Any] = []
    worker = threading.Thread(target=lambda: result.append(engine.analyze("あ")))
    worker.start()
    assert fake_lib.analyze_started.wait(5)
    engine.close()  # must not destroy while analyze is running
    assert engine.closed
    assert fake_lib.destroyed == []
    with pytest.raises(PymecariError):
        engine.analyze("x")
    fake_lib.analyze_gate.set()
    worker.join(5)
    assert result == [{"echo": "あ"}]
    assert fake_lib.destroyed == [FakeLib.HANDLE]  # destroyed by the last in-flight call


def test_del_releases_engine(fake_lib: FakeLib) -> None:
    engine = _native.NativeEngine(b"model")
    del engine
    import gc

    gc.collect()
    assert fake_lib.destroyed == [FakeLib.HANDLE]


# --------------------------------------------------------------------------- load_library


@pytest.fixture
def fresh_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_native, "_lib", None)


@pytest.mark.usefixtures("fresh_loader")
def test_missing_library(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PYMECARI_NATIVE_LIB", str(tmp_path / "nope.so"))
    with pytest.raises(NativeLibraryError, match="not found"):
        _native.load_library()


@pytest.mark.usefixtures("fresh_loader")
def test_not_a_library(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bogus = tmp_path / _native.library_filename()
    bogus.write_bytes(b"not a shared library")
    monkeypatch.setenv("PYMECARI_NATIVE_LIB", str(bogus))
    with pytest.raises(NativeLibraryError, match="could not load"):
        _native.load_library()


@pytest.mark.usefixtures("fresh_loader")
def test_abi_mismatch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Fn:
        def __init__(self, value: Any) -> None:
            self.value = value
            self.argtypes: Any = None
            self.restype: Any = None

        def __call__(self, *args: Any) -> Any:
            return self.value

    class Lib:
        def __getattr__(self, name: str) -> Fn:
            fn = Fn(99)
            object.__setattr__(self, name, fn)
            return fn

    lib_file = tmp_path / _native.library_filename()
    lib_file.write_bytes(b"")
    monkeypatch.setenv("PYMECARI_NATIVE_LIB", str(lib_file))
    monkeypatch.setattr(_native.ctypes, "CDLL", lambda path: Lib())
    with pytest.raises(NativeLibraryError, match="ABI version 99"):
        _native.load_library()


def test_library_filename() -> None:
    assert _native.library_filename() in {
        "libmecari_capi.so",
        "libmecari_capi.dylib",
        "mecari_capi.dll",
    }
