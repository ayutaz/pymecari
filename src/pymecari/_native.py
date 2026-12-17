"""ctypes bindings for the ``mecari_capi`` shared library.

The C ABI is defined in ``native/include/pymecari/mecari_capi.h``. Every
function gets explicit ``argtypes``/``restype``; every buffer handed out by the
library is released with ``mecari_free``. ctypes releases the GIL during the
foreign call, so :meth:`NativeEngine.analyze` runs in parallel from threads.
"""

from __future__ import annotations

import ctypes
import json
import mmap
import os
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from .errors import (
    AnalysisError,
    ModelLoadError,
    NativeLibraryError,
    PymecariError,
)

__all__ = [
    "EXPECTED_ABI_VERSION",
    "OUTPUT_COMPACT_JSON",
    "OUTPUT_JSON",
    "OUTPUT_PRON",
    "NativeEngine",
    "NativePronAligner",
    "abi_version",
    "build_info",
    "count_moras",
    "is_special_pron",
    "library_filename",
    "load_library",
    "normalize",
    "split_moras",
]

#: ABI version this module was written against (``MECARI_CAPI_ABI_VERSION``).
EXPECTED_ABI_VERSION: Final = 1

#: Minor ABI version that added mecari_engine_analyze / mecari_engine_analyze_batch.
_MINOR_BATCH: Final = 1
#: Minor ABI version that added mecari_engine_create_ex (MECARI_CREATE_NO_COPY).
_MINOR_CREATE_EX: Final = 2
_CREATE_NO_COPY: Final = 1
#: Minor ABI version that added mecari_engine_analyze_markup(_corpus).
_MINOR_MARKUP: Final = 3
_MARKUP_IGNORE_ACCENT: Final = 1
#: Minor ABI version that added foreign_to_kana and the pronunciation aligner.
_MINOR_AUX: Final = 4
_ALIGN_ROBUST: Final = 1
_TO_PRON_TENJI: Final = 1

# Output formats (MECARI_OUTPUT_* in mecari_capi.h).
OUTPUT_JSON: Final = 0
OUTPUT_COMPACT_JSON: Final = 1
OUTPUT_PRON: Final = 2

# Status codes (absl::StatusCode numbering), see mecari_capi.h.
MECARI_OK: Final = 0
_STATUS_NAMES: Final[dict[int, str]] = {
    0: "OK",
    1: "CANCELLED",
    2: "UNKNOWN",
    3: "INVALID_ARGUMENT",
    5: "NOT_FOUND",
    8: "RESOURCE_EXHAUSTED",
    9: "FAILED_PRECONDITION",
    11: "OUT_OF_RANGE",
    12: "UNIMPLEMENTED",
    13: "INTERNAL",
}

_c_char_pp = ctypes.POINTER(ctypes.c_void_p)  # char** (kept as void* so we can free it)
_c_size_p = ctypes.POINTER(ctypes.c_size_t)


def library_filename() -> str:
    """File name of the shared library on this platform."""
    platform: str = sys.platform
    if platform == "win32":
        return "mecari_capi.dll"
    if platform == "darwin":
        return "libmecari_capi.dylib"
    return "libmecari_capi.so"


def _candidate_paths() -> list[Path]:
    env = os.environ.get("PYMECARI_NATIVE_LIB")
    if env:
        return [Path(env)]
    return [Path(__file__).resolve().parent / "_lib" / library_filename()]


def _configure(lib: ctypes.CDLL) -> None:
    """Set argtypes/restype of every exported function."""
    vp = ctypes.c_void_p
    lib.mecari_capi_abi_version.argtypes = []
    lib.mecari_capi_abi_version.restype = ctypes.c_uint32

    lib.mecari_build_info.argtypes = []
    lib.mecari_build_info.restype = ctypes.c_char_p

    lib.mecari_engine_create.argtypes = [
        ctypes.c_char_p,  # const uint8_t* data
        ctypes.c_size_t,
        ctypes.c_uint64,
        ctypes.POINTER(vp),  # MecariEngine** out_engine
        _c_char_pp,
    ]
    lib.mecari_engine_create.restype = ctypes.c_int

    lib.mecari_engine_destroy.argtypes = [vp]
    lib.mecari_engine_destroy.restype = None

    lib.mecari_engine_info_json.argtypes = [vp, _c_char_pp, _c_size_p, _c_char_pp]
    lib.mecari_engine_info_json.restype = ctypes.c_int

    lib.mecari_engine_analyze_json.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_analyze_json.restype = ctypes.c_int

    lib.mecari_engine_analyze_corpus.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_analyze_corpus.restype = ctypes.c_int

    lib.mecari_normalize.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_int,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_normalize.restype = ctypes.c_int

    lib.mecari_split_moras_json.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_split_moras_json.restype = ctypes.c_int

    lib.mecari_count_moras.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.mecari_count_moras.restype = ctypes.c_size_t

    lib.mecari_is_special_pron.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.mecari_is_special_pron.restype = ctypes.c_int

    lib.mecari_free.argtypes = [vp]
    lib.mecari_free.restype = None

    # ABI v1 minor 1 (optional: older libraries do not have these symbols).
    try:
        minor_fn = lib.mecari_capi_abi_minor_version
    except AttributeError:
        return
    minor_fn.argtypes = []
    minor_fn.restype = ctypes.c_uint32
    if int(minor_fn()) < _MINOR_BATCH:
        return
    lib.mecari_engine_analyze.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_int,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_analyze.restype = ctypes.c_int
    lib.mecari_engine_analyze_batch.argtypes = [
        vp,
        ctypes.POINTER(ctypes.c_char_p),  # const char* const* texts
        ctypes.POINTER(ctypes.c_size_t),  # const size_t* text_lens
        ctypes.c_size_t,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_int32),  # const int32_t* cancel_flag
        ctypes.POINTER(vp),  # MecariBatch** out_batch
        _c_char_pp,
    ]
    lib.mecari_engine_analyze_batch.restype = ctypes.c_int
    lib.mecari_batch_view.argtypes = [
        vp,
        ctypes.POINTER(ctypes.POINTER(ctypes.c_int32)),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_uint64)),
        ctypes.POINTER(vp),
        _c_size_p,
    ]
    lib.mecari_batch_view.restype = ctypes.c_size_t
    lib.mecari_batch_destroy.argtypes = [vp]
    lib.mecari_batch_destroy.restype = None
    if int(minor_fn()) < _MINOR_CREATE_EX:
        return
    lib.mecari_engine_create_ex.argtypes = [
        vp,  # const uint8_t* data (address)
        ctypes.c_size_t,
        ctypes.c_uint64,
        ctypes.c_uint32,
        ctypes.POINTER(vp),
        _c_char_pp,
    ]
    lib.mecari_engine_create_ex.restype = ctypes.c_int
    if int(minor_fn()) < _MINOR_MARKUP:
        return
    lib.mecari_engine_analyze_markup.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_int,
        ctypes.c_uint32,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_analyze_markup.restype = ctypes.c_int
    lib.mecari_engine_analyze_markup_corpus.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_uint32,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_analyze_markup_corpus.restype = ctypes.c_int
    if int(minor_fn()) >= _MINOR_AUX:
        _configure_aux(lib)


def _configure_aux(lib: ctypes.CDLL) -> None:
    """argtypes/restype of the minor 4 functions (foreign_to_kana, pron aligner)."""
    vp = ctypes.c_void_p
    lib.mecari_engine_foreign_to_kana.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_engine_foreign_to_kana.restype = ctypes.c_int
    lib.mecari_pron_aligner_create.argtypes = [
        vp,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        _c_char_pp,
    ]
    lib.mecari_pron_aligner_create.restype = ctypes.c_int
    lib.mecari_pron_aligner_destroy.argtypes = [vp]
    lib.mecari_pron_aligner_destroy.restype = None
    for fn in (lib.mecari_pron_aligner_align, lib.mecari_pron_aligner_to_pron):
        fn.argtypes = [
            vp,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_uint32,
            _c_char_pp,
            _c_size_p,
            _c_char_pp,
        ]
        fn.restype = ctypes.c_int


_lib: ctypes.CDLL | None = None
_lib_lock = threading.Lock()


def load_library() -> ctypes.CDLL:
    """Load (once) and return the native library.

    Search order: ``$PYMECARI_NATIVE_LIB``, then ``pymecari/_lib/<platform name>``.
    Raises :class:`NativeLibraryError` when the library is missing, cannot be
    loaded, lacks a symbol, or has an incompatible ABI version.
    """
    global _lib  # noqa: PLW0603
    lib = _lib
    if lib is not None:
        return lib
    with _lib_lock:
        if _lib is not None:
            return _lib
        errors: list[str] = []
        for path in _candidate_paths():
            if not path.is_file():
                errors.append(f"{path}: not found")
                continue
            try:
                loaded = ctypes.CDLL(str(path))
            except OSError as exc:
                errors.append(f"{path}: {exc}")
                continue
            try:
                _configure(loaded)
            except AttributeError as exc:
                raise NativeLibraryError(
                    f"{path} is not a compatible mecari_capi library: {exc}"
                ) from exc
            version = int(loaded.mecari_capi_abi_version())
            if version != EXPECTED_ABI_VERSION:
                raise NativeLibraryError(
                    f"{path} has ABI version {version}, but this pymecari expects "
                    f"{EXPECTED_ABI_VERSION}; reinstall pymecari or rebuild the native library"
                )
            _lib = loaded
            return loaded
        raise NativeLibraryError(
            "could not load the pymecari native library ("
            + "; ".join(errors)
            + "). Install a pymecari wheel for your platform, build it with "
            "`python scripts/build_native.py`, or set PYMECARI_NATIVE_LIB."
        )


# --------------------------------------------------------------------------- helpers


def _encode(text: str, what: str = "text") -> bytes:
    if not isinstance(text, str):
        raise TypeError(f"{what} must be str, not {type(text).__name__}")
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:  # lone surrogates
        raise AnalysisError(
            f"{what} is not valid Unicode (cannot be encoded as UTF-8): {exc}"
        ) from exc


def _take_string(lib: ctypes.CDLL, ptr: ctypes.c_void_p) -> str | None:
    """Copy a NUL-terminated library string and free it."""
    if not ptr.value:
        return None
    try:
        raw = ctypes.string_at(ptr.value)
    finally:
        lib.mecari_free(ptr)
    return raw.decode("utf-8", errors="replace")


def _take_buffer(lib: ctypes.CDLL, ptr: ctypes.c_void_p, length: int) -> bytes:
    """Copy ``length`` bytes from a library buffer and free it."""
    if not ptr.value:
        return b""
    try:
        return ctypes.string_at(ptr.value, length)
    finally:
        lib.mecari_free(ptr)


def _raise_status(
    status: int,
    message: str | None,
    default: type[PymecariError],
    context: str,
) -> None:
    name = _STATUS_NAMES.get(status, f"status {status}")
    detail = message or "(no message)"
    raise default(f"{context} failed [{name}]: {detail}", status=status)


def _call_out(
    lib: ctypes.CDLL,
    func: Callable[..., int],
    args: tuple[Any, ...],
    error_type: type[PymecariError],
    context: str,
) -> bytes:
    """Call ``func(*args, &out, &out_len, &err)`` and return the output bytes."""
    out = ctypes.c_void_p()
    out_len = ctypes.c_size_t()
    err = ctypes.c_void_p()
    status = int(func(*args, ctypes.byref(out), ctypes.byref(out_len), ctypes.byref(err)))
    message = _take_string(lib, err)
    if status != MECARI_OK:
        _take_buffer(lib, out, 0)  # never leak a partially produced buffer
        _raise_status(status, message, error_type, context)
    return _take_buffer(lib, out, out_len.value)


# --------------------------------------------------------------------------- module functions


def abi_version() -> int:
    """ABI version reported by the loaded native library."""
    return int(load_library().mecari_capi_abi_version())


def abi_minor_version() -> int:
    """Minor ABI version of the loaded library (0 when it predates the minor version)."""
    lib = load_library()
    try:
        return int(lib.mecari_capi_abi_minor_version())
    except AttributeError:
        return 0


def has_batch_api() -> bool:
    """True when the library has mecari_engine_analyze / mecari_engine_analyze_batch."""
    return abi_minor_version() >= _MINOR_BATCH


def has_no_copy_create() -> bool:
    """True when the library can use model bytes in place (mecari_engine_create_ex)."""
    return abi_minor_version() >= _MINOR_CREATE_EX


def has_aux_api() -> bool:
    """Whether the library has foreign_to_kana and the pronunciation aligner (minor >= 4)."""
    return abi_minor_version() >= _MINOR_AUX


def has_markup_api() -> bool:
    """True when the library can analyze mcorpus markup (mecari_engine_analyze_markup)."""
    return abi_minor_version() >= _MINOR_MARKUP


def build_info() -> dict[str, Any]:
    """Build information of the native library (compiler, upstream commit, ...)."""
    raw = load_library().mecari_build_info()
    info: dict[str, Any] = json.loads(raw.decode("utf-8")) if raw else {}
    return info


def normalize(text: str, *, for_braille: bool = False) -> str:
    """Mecari input normalization (``NormalizeAndRewrite``)."""
    lib = load_library()
    data = _encode(text)
    out = _call_out(
        lib,
        lib.mecari_normalize,
        (data, len(data), 1 if for_braille else 0),
        AnalysisError,
        "mecari_normalize",
    )
    return out.decode("utf-8")


def split_moras(pron: str) -> list[str]:
    """Split a pronunciation into moras (non-mora characters become single code points)."""
    lib = load_library()
    data = _encode(pron, "pron")
    out = _call_out(
        lib, lib.mecari_split_moras_json, (data, len(data)), AnalysisError, "split_moras"
    )
    moras = json.loads(out.decode("utf-8"))
    return [str(m) for m in moras]


def count_moras(pron: str) -> int:
    """Number of moras of ``pron`` (``LengthInMora``)."""
    lib = load_library()
    data = _encode(pron, "pron")
    return int(lib.mecari_count_moras(data, len(data)))


def is_special_pron(pron: str) -> bool:
    """True for special Mecari pronunciations (``∅``, ``*``, ``sil``, ...)."""
    lib = load_library()
    data = _encode(pron, "pron")
    return bool(lib.mecari_is_special_pron(data, len(data)))


# --------------------------------------------------------------------------- engine


class NativeEngine:
    """Owns one ``MecariEngine*``.

    The engine is immutable, so :meth:`analyze` may be called concurrently from
    many threads. :meth:`close` never races with in-flight calls: it marks the
    engine closed and the last in-flight call (or ``close`` itself, when idle)
    destroys the native handle.
    """

    def __init__(
        self,
        data: bytes | bytearray | memoryview | mmap.mmap,
        *,
        max_decompressed_bytes: int = 0,
        no_copy: bool = False,
    ) -> None:
        """Create the engine from model bytes (``.bin.xz`` or raw ``.bin``).

        ``no_copy=True`` (needs :func:`has_no_copy_create`): ``data`` must be a
        writable buffer, typically an ``mmap.ACCESS_COPY`` mapping of a raw ``.bin``.
        The library may then use it in place; this engine keeps a reference and
        releases it (closing an ``mmap``) only after the native engine is destroyed.
        The caller must not modify the buffer.
        """
        self._handle: int | None = None
        self._closed = True
        self._inflight = 0
        self._lock = threading.Lock()
        self._keepalive: tuple[Any, ...] = ()
        if not isinstance(data, bytes | bytearray | memoryview | mmap.mmap):
            raise TypeError(f"data must be bytes, not {type(data).__name__}")
        if max_decompressed_bytes < 0:
            raise ValueError("max_decompressed_bytes must be >= 0")
        self._lib = load_library()
        engine = ctypes.c_void_p()
        err = ctypes.c_void_p()
        if no_copy:
            if not has_no_copy_create():
                raise PymecariError("this native library cannot use model bytes in place")
            size = len(data)
            if size == 0:
                raise ModelLoadError("Model buffer is empty.")
            view = (ctypes.c_char * size).from_buffer(data)
            status = int(
                self._lib.mecari_engine_create_ex(
                    ctypes.addressof(view),
                    size,
                    max_decompressed_bytes,
                    _CREATE_NO_COPY,
                    ctypes.byref(engine),
                    ctypes.byref(err),
                )
            )
            keep: tuple[Any, ...] = (view, data)
        else:
            payload = bytes(data)
            status = int(
                self._lib.mecari_engine_create(
                    payload,
                    len(payload),
                    max_decompressed_bytes,
                    ctypes.byref(engine),
                    ctypes.byref(err),
                )
            )
            keep = ()
        message = _take_string(self._lib, err)
        if status != MECARI_OK or not engine.value:
            if engine.value:
                self._lib.mecari_engine_destroy(engine)
            del keep
            _raise_status(status or 2, message, ModelLoadError, "loading the model")
        self._keepalive = keep
        self._handle = engine.value
        self._closed = False

    def _destroy(self, handle: int) -> None:
        """Destroy the native engine, then release the model buffer it may borrow."""
        self._lib.mecari_engine_destroy(ctypes.c_void_p(handle))
        keep, self._keepalive = self._keepalive, ()
        view = keep[0] if keep else None
        data = keep[1] if len(keep) > 1 else None
        del keep, view  # the ctypes view must go before the mmap can close
        if isinstance(data, mmap.mmap):
            try:  # noqa: SIM105 - also runs from __del__ at interpreter shutdown
                data.close()
            except (BufferError, ValueError):
                pass

    # -- lifetime -----------------------------------------------------------

    @property
    def closed(self) -> bool:
        return self._closed

    def _enter(self) -> ctypes.c_void_p:
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the engine is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._destroy(handle)

    def close(self) -> None:
        """Release the native engine (idempotent). Later calls raise PymecariError."""
        handle: int | None = None
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._destroy(handle)

    def __del__(self) -> None:
        # Attributes may be missing if __init__ failed early.
        if getattr(self, "_handle", None) is None:
            return
        try:  # noqa: SIM105 - contextlib may be gone at interpreter shutdown
            self.close()
        except Exception:  # pragma: no cover - interpreter shutdown
            pass

    def __enter__(self) -> NativeEngine:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- calls ----------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        """``mecari_engine_info_json``: has_pitch_accent, pron_type, model_kind."""
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_info_json,
                (handle,),
                PymecariError,
                "mecari_engine_info_json",
            )
        finally:
            self._exit()
        info: dict[str, Any] = json.loads(out.decode("utf-8"))
        return info

    def analyze(self, text: str) -> dict[str, Any]:
        """Analyze ``text`` and return the decoded JSON (schema: mecari_capi.h)."""
        data = _encode(text)
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_json,
                (handle, data, len(data)),
                AnalysisError,
                "analysis",
            )
        finally:
            self._exit()
        result: dict[str, Any] = json.loads(out.decode("utf-8"))
        return result

    @property
    def has_batch_api(self) -> bool:
        """True when the loaded library has the output-format and batch functions."""
        return has_batch_api()

    def analyze_raw(self, text: str, output_format: int) -> bytes:
        """``mecari_engine_analyze``: the analysis of ``text`` in ``output_format`` (raw bytes)."""
        data = _encode(text)
        handle = self._enter()
        try:
            return _call_out(
                self._lib,
                self._lib.mecari_engine_analyze,
                (handle, data, len(data), output_format),
                AnalysisError,
                "analysis",
            )
        finally:
            self._exit()

    def analyze_many(
        self,
        texts: Sequence[str],
        output_format: int,
        *,
        num_threads: int,
        cancel: ctypes.c_int32 | None = None,
    ) -> tuple[list[int], list[bytes]]:
        """``mecari_engine_analyze_batch``: analyze ``texts`` on native threads.

        Returns ``(statuses, items)`` in input order: ``items[i]`` is the output
        when ``statuses[i] == 0``, otherwise the UTF-8 error message. The GIL is
        released for the whole batch. ``cancel`` (optional) is a ``c_int32``;
        setting its value to non-zero from another thread stops items that have
        not started (they get status 1 = CANCELLED).
        """
        n = len(texts)
        encoded = [_encode(t, f"texts[{i}]") for i, t in enumerate(texts)]
        arr = (ctypes.c_char_p * n)(*encoded)
        lens = (ctypes.c_size_t * n)(*(len(b) for b in encoded))
        out = ctypes.c_void_p()
        err = ctypes.c_void_p()
        handle = self._enter()
        try:
            status = int(
                self._lib.mecari_engine_analyze_batch(
                    handle,
                    arr,
                    lens,
                    n,
                    output_format,
                    max(0, int(num_threads)),
                    ctypes.byref(cancel) if cancel is not None else None,
                    ctypes.byref(out),
                    ctypes.byref(err),
                )
            )
        finally:
            self._exit()
        message = _take_string(self._lib, err)
        if status != MECARI_OK:
            if out.value:
                self._lib.mecari_batch_destroy(out)
            _raise_status(status, message, AnalysisError, "batch analysis")
        try:
            st_p = ctypes.POINTER(ctypes.c_int32)()
            off_p = ctypes.POINTER(ctypes.c_uint64)()
            data_p = ctypes.c_void_p()
            data_len = ctypes.c_size_t()
            count = int(
                self._lib.mecari_batch_view(
                    out,
                    ctypes.byref(st_p),
                    ctypes.byref(off_p),
                    ctypes.byref(data_p),
                    ctypes.byref(data_len),
                )
            )
            if count != n:
                raise AnalysisError(f"native batch returned {count} items for {n} texts")
            statuses = st_p[:n] if n else []
            offsets = off_p[: n + 1] if n else [0]
            blob = (
                ctypes.string_at(data_p.value, data_len.value)
                if data_p.value and data_len.value
                else b""
            )
        finally:
            self._lib.mecari_batch_destroy(out)
        items = [blob[offsets[i] : offsets[i + 1]] for i in range(n)]
        return statuses, items

    def foreign_to_kana(self, text: str) -> list[dict[str, Any]]:
        """``mecari_engine_foreign_to_kana``: ``[{"surface", "pron" | None}, ...]``."""
        if not has_aux_api():
            raise NativeLibraryError(
                "the native library is too old for foreign_to_kana (needs C ABI v1 minor >= 4)"
            )
        data = _encode(text)
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_foreign_to_kana,
                (handle, data, len(data)),
                AnalysisError,
                "foreign_to_kana",
            )
        finally:
            self._exit()
        words: list[dict[str, Any]] = json.loads(out.decode("utf-8"))
        return words

    def analyze_markup_raw(
        self, markup: str, output_format: int, *, ignore_accent: bool = False
    ) -> bytes:
        """``mecari_engine_analyze_markup``: ``markup`` analyzed with its annotations as
        constraints, in ``output_format`` (raw bytes). Needs ABI minor >= 3."""
        if not has_markup_api():
            raise NativeLibraryError(
                "the native library is too old for markup analysis (needs C ABI v1 minor >= 3)"
            )
        data = _encode(markup, "markup")
        handle = self._enter()
        try:
            return _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_markup,
                (
                    handle,
                    data,
                    len(data),
                    output_format,
                    _MARKUP_IGNORE_ACCENT if ignore_accent else 0,
                ),
                AnalysisError,
                "markup analysis",
            )
        finally:
            self._exit()

    def analyze_markup_corpus(
        self, markup: str, output_format: str = "mcorpus", *, ignore_accent: bool = False
    ) -> str:
        """Constrained analysis serialized like the official CLI (``mcorpus`` / ``ltsv``)."""
        if not has_markup_api():
            raise NativeLibraryError(
                "the native library is too old for markup analysis (needs C ABI v1 minor >= 3)"
            )
        data = _encode(markup, "markup")
        fmt = _encode(output_format, "output_format")
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_markup_corpus,
                (handle, data, len(data), fmt, _MARKUP_IGNORE_ACCENT if ignore_accent else 0),
                AnalysisError,
                "markup analysis",
            )
        finally:
            self._exit()
        return out.decode("utf-8")

    def analyze_corpus(self, text: str, output_format: str = "mcorpus") -> str:
        """Serialize like the official CLI (``mcorpus`` or ``ltsv``)."""
        data = _encode(text)
        fmt = _encode(output_format, "output_format")
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_corpus,
                (handle, data, len(data), fmt),
                AnalysisError,
                "analysis",
            )
        finally:
            self._exit()
        return out.decode("utf-8")


class NativePronAligner:
    """Owns one ``MecariPronAligner*`` (``mecari_pron_aligner.bin``, C ABI v1 minor >= 4).

    Immutable, so the methods may be called concurrently; :meth:`close` waits for
    in-flight calls like :class:`NativeEngine`.
    """

    def __init__(self, data: bytes | bytearray | memoryview) -> None:
        self._handle: int | None = None
        self._closed = True
        self._inflight = 0
        self._lock = threading.Lock()
        if not isinstance(data, bytes | bytearray | memoryview):
            raise TypeError(f"data must be bytes, not {type(data).__name__}")
        self._lib = load_library()
        if not has_aux_api():
            raise NativeLibraryError(
                "the native library is too old for the pronunciation aligner "
                "(needs C ABI v1 minor >= 4)"
            )
        payload = bytes(data)
        handle = ctypes.c_void_p()
        err = ctypes.c_void_p()
        status = int(
            self._lib.mecari_pron_aligner_create(
                payload, len(payload), 0, ctypes.byref(handle), ctypes.byref(err)
            )
        )
        message = _take_string(self._lib, err)
        if status != MECARI_OK or not handle.value:
            if handle.value:
                self._lib.mecari_pron_aligner_destroy(handle)
            _raise_status(status or 2, message, ModelLoadError, "loading the pronunciation aligner")
        self._handle = handle.value
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _enter(self) -> ctypes.c_void_p:
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the pronunciation aligner is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_pron_aligner_destroy(ctypes.c_void_p(handle))

    def close(self) -> None:
        """Release the native aligner (idempotent)."""
        handle: int | None = None
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_pron_aligner_destroy(ctypes.c_void_p(handle))

    def __del__(self) -> None:
        if getattr(self, "_handle", None) is None:
            return
        try:  # noqa: SIM105 - contextlib may be gone at interpreter shutdown
            self.close()
        except Exception:  # pragma: no cover - interpreter shutdown
            pass

    def _call(self, fn_name: str, a: str, b: str, flags: int, context: str) -> bytes:
        da = _encode(a, "surface")
        db = _encode(b, "pron")
        handle = self._enter()
        try:
            return _call_out(
                self._lib,
                getattr(self._lib, fn_name),
                (handle, da, len(da), db, len(db), flags),
                AnalysisError,
                context,
            )
        finally:
            self._exit()

    def align(self, surface: str, pron: str, *, robust: bool = False) -> dict[str, Any]:
        """``mecari_pron_aligner_align``: ``{"cost": int | None, "alignment": [[s, p], ...]}``."""
        out = self._call(
            "mecari_pron_aligner_align",
            surface,
            pron,
            _ALIGN_ROBUST if robust else 0,
            "pronunciation alignment",
        )
        result: dict[str, Any] = json.loads(out.decode("utf-8"))
        return result

    def to_pron(self, surface: str, reading: str, *, for_tenji: bool = False) -> str:
        """``mecari_pron_aligner_to_pron``: the pronunciation of ``reading``."""
        out = self._call(
            "mecari_pron_aligner_to_pron",
            surface,
            reading,
            _TO_PRON_TENJI if for_tenji else 0,
            "reading to pronunciation",
        )
        return out.decode("utf-8")
