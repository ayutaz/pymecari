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
    "ANALYZE_APPLY_MARKUP_CONSTRAINTS",
    "ANALYZE_IGNORE_MARKUP_PITCH_ACCENT",
    "ANALYZE_NORMALIZE_INPUT",
    "ANALYZE_PREDICT_ACCENTS",
    "EXPECTED_ABI_VERSION",
    "INPUT_CORPUS",
    "INPUT_DETECT",
    "INPUT_PLAIN",
    "OUTPUT_COMPACT_JSON",
    "OUTPUT_JSON",
    "OUTPUT_LTSV",
    "OUTPUT_MCORPUS",
    "OUTPUT_PARTS_JSON",
    "OUTPUT_PRON",
    "NativeEngine",
    "NativeForeignToKanaAdapter",
    "NativePronAligner",
    "NativeTenjiAdapter",
    "abi_version",
    "build_info",
    "count_moras",
    "has_analyze_ex_api",
    "has_cancel_flag_api",
    "has_diagnostics_api",
    "has_model_validation_api",
    "has_nbest_api",
    "has_standalone_foreign_api",
    "has_tenji_api",
    "is_special_pron",
    "kana_to_tenji",
    "library_filename",
    "load_library",
    "normalize",
    "split_moras",
    "tenji_to_hiragana",
    "validate_model",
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
# Minor ABI version that added the Google Tenji adapter and rule converters.
_MINOR_TENJI: Final = 5
# Minor ABI version that added mecari_engine_analyze_ex.
_MINOR_ANALYZE_EX: Final = 6
_MINOR_FOREIGN_STANDALONE: Final = 6
# Minor ABI version that added bounded AnalyzerDiagnostics JSON.
_MINOR_DIAGNOSTICS: Final = 7
# Minor ABI version that added the atomic batch cancellation setter.
_MINOR_CANCEL_FLAG: Final = 8
_MINOR_LTSV: Final = 9
_MINOR_PARTS: Final = 10
# Minor ABI version that added explicit model validation.
_MINOR_MODEL_VALIDATION: Final = 11
# Minor ABI version that added bounded N-best candidate JSON.
_MINOR_NBEST: Final = 12
_MAX_NBEST: Final = 64

# Output formats (MECARI_OUTPUT_* in mecari_capi.h).
OUTPUT_JSON: Final = 0
OUTPUT_COMPACT_JSON: Final = 1
OUTPUT_PRON: Final = 2
OUTPUT_MCORPUS: Final = 3
OUTPUT_LTSV: Final = 4
OUTPUT_PARTS_JSON: Final = 5
INPUT_PLAIN: Final = 0
INPUT_CORPUS: Final = 1
INPUT_DETECT: Final = 2
INPUT_LTSV: Final = 3
ANALYZE_NORMALIZE_INPUT: Final = 1 << 0
ANALYZE_PREDICT_ACCENTS: Final = 1 << 1
ANALYZE_APPLY_MARKUP_CONSTRAINTS: Final = 1 << 2
ANALYZE_IGNORE_MARKUP_PITCH_ACCENT: Final = 1 << 3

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


def _configure(lib: ctypes.CDLL) -> None:  # noqa: PLR0915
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
    if int(minor_fn()) >= _MINOR_TENJI:
        _configure_tenji(lib)
    if int(minor_fn()) >= _MINOR_FOREIGN_STANDALONE:
        _configure_foreign_standalone(lib)
    if int(minor_fn()) >= _MINOR_ANALYZE_EX:
        lib.mecari_engine_analyze_ex.argtypes = [
            vp,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint32,
            _c_char_pp,
            _c_size_p,
            _c_char_pp,
        ]
        lib.mecari_engine_analyze_ex.restype = ctypes.c_int
    if int(minor_fn()) >= _MINOR_DIAGNOSTICS:
        lib.mecari_engine_analyze_diagnostics.argtypes = [
            vp,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_uint64,
            _c_char_pp,
            _c_size_p,
            _c_char_pp,
        ]
        lib.mecari_engine_analyze_diagnostics.restype = ctypes.c_int
    if int(minor_fn()) >= _MINOR_CANCEL_FLAG:
        lib.mecari_cancel_flag_store.argtypes = [
            ctypes.POINTER(ctypes.c_int32),
            ctypes.c_int32,
        ]
        lib.mecari_cancel_flag_store.restype = None
    if int(minor_fn()) >= _MINOR_MODEL_VALIDATION:
        lib.mecari_engine_validate_model.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_uint64,
            ctypes.c_uint32,
            _c_char_pp,
            _c_size_p,
            _c_char_pp,
        ]
        lib.mecari_engine_validate_model.restype = ctypes.c_int
    if int(minor_fn()) >= _MINOR_NBEST:
        lib.mecari_engine_analyze_nbest_json.argtypes = [
            vp,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_uint64,
            _c_char_pp,
            _c_size_p,
            _c_char_pp,
        ]
        lib.mecari_engine_analyze_nbest_json.restype = ctypes.c_int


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


def _configure_tenji(lib: ctypes.CDLL) -> None:
    """Configure the ABI v1 minor 5 Google Tenji functions."""
    vp = ctypes.c_void_p
    lib.mecari_tenji_create.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint64,
        ctypes.POINTER(vp),
        _c_char_pp,
    ]
    lib.mecari_tenji_create.restype = ctypes.c_int
    lib.mecari_tenji_destroy.argtypes = [vp]
    lib.mecari_tenji_destroy.restype = None
    for name in (
        "mecari_tenji_kana_to_tenji",
        "mecari_tenji_to_hiragana",
    ):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_char_p, ctypes.c_size_t, _c_char_pp, _c_size_p, _c_char_pp]
        fn.restype = ctypes.c_int


def _configure_foreign_standalone(lib: ctypes.CDLL) -> None:
    """Configure the standalone auxiliary foreign-to-kana adapter."""
    vp = ctypes.c_void_p
    lib.mecari_foreign_to_kana_create.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint64,
        ctypes.POINTER(vp),
        _c_char_pp,
    ]
    lib.mecari_foreign_to_kana_create.restype = ctypes.c_int
    lib.mecari_foreign_to_kana_destroy.argtypes = [vp]
    lib.mecari_foreign_to_kana_destroy.restype = None
    lib.mecari_foreign_to_kana_convert.argtypes = [
        vp,
        ctypes.c_char_p,
        ctypes.c_size_t,
        _c_char_pp,
        _c_size_p,
        _c_char_pp,
    ]
    lib.mecari_foreign_to_kana_convert.restype = ctypes.c_int
    for name in (
        "mecari_tenji_japanese_to_kana",
        "mecari_tenji_japanese_to_tenji",
    ):
        fn = getattr(lib, name)
        fn.argtypes = [vp, ctypes.c_char_p, ctypes.c_size_t, _c_char_pp, _c_size_p, _c_char_pp]
        fn.restype = ctypes.c_int


_lib: ctypes.CDLL | None = None
_lib_lock = threading.Lock()
_lib_owner_pid = os.getpid()


def load_library() -> ctypes.CDLL:
    """Load (once) and return the native library.

    Search order: ``$PYMECARI_NATIVE_LIB``, then ``pymecari/_lib/<platform name>``.
    Raises :class:`NativeLibraryError` when the library is missing, cannot be
    loaded, lacks a symbol, or has an incompatible ABI version.
    """
    global _lib, _lib_lock, _lib_owner_pid  # noqa: PLW0603
    current_pid = os.getpid()
    if _lib_owner_pid != current_pid:
        # A fork can copy a locked threading.Lock while its owner thread no
        # longer exists.  The CDLL itself is safe to reuse; the Python gate is
        # process-local and must be replaced before touching it.
        _lib_lock = threading.Lock()
        _lib_owner_pid = current_pid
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


def has_tenji_api() -> bool:
    """Whether the library provides the ABI v1 minor 5 Tenji adapter."""
    return abi_minor_version() >= _MINOR_TENJI


def has_standalone_foreign_api() -> bool:
    """Whether the library provides the standalone foreign model adapter."""
    return abi_minor_version() >= _MINOR_FOREIGN_STANDALONE


def has_markup_api() -> bool:
    """True when the library can analyze mcorpus markup (mecari_engine_analyze_markup)."""
    return abi_minor_version() >= _MINOR_MARKUP


def has_analyze_ex_api() -> bool:
    """True when explicit upstream-style analysis options are available."""
    return abi_minor_version() >= _MINOR_ANALYZE_EX


def has_diagnostics_api() -> bool:
    """Whether the native library exposes the bounded diagnostics pass."""
    return abi_minor_version() >= _MINOR_DIAGNOSTICS


def has_cancel_flag_api() -> bool:
    """Whether the native library can atomically update a batch cancel flag."""
    return abi_minor_version() >= _MINOR_CANCEL_FLAG


def has_model_validation_api() -> bool:
    """Whether the native library exposes explicit model validation."""
    return abi_minor_version() >= _MINOR_MODEL_VALIDATION


def has_nbest_api() -> bool:
    """Whether the native library exposes bounded N-best candidate JSON."""
    return abi_minor_version() >= _MINOR_NBEST


def build_info() -> dict[str, Any]:
    """Build information of the native library (compiler, upstream commit, ...)."""
    raw = load_library().mecari_build_info()
    info: dict[str, Any] = json.loads(raw.decode("utf-8")) if raw else {}
    return info


def check_decompression_limit(value: int) -> None:
    """Reject values that ctypes would silently truncate at the ABI boundary."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("max_decompressed_bytes must be an integer")
    if not 0 <= value < 1 << 64:
        raise ValueError("max_decompressed_bytes must fit in uint64")


def validate_model(
    data: bytes | bytearray | memoryview,
    *,
    max_decompressed_bytes: int = 0,
) -> dict[str, Any]:
    """Validate model bytes and return native model metadata.

    The bytes are copied by the native function and are never retained. This
    performs the same bounded validation used by engine construction.
    """
    if not has_model_validation_api():
        raise NativeLibraryError(
            "the native library is too old for model validation (needs C ABI v1 minor >= 11)"
        )
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"data must be bytes, not {type(data).__name__}")
    check_decompression_limit(max_decompressed_bytes)
    payload = bytes(data)
    lib = load_library()
    out = ctypes.c_void_p()
    out_len = ctypes.c_size_t()
    err = ctypes.c_void_p()
    status = int(
        lib.mecari_engine_validate_model(
            payload,
            len(payload),
            max_decompressed_bytes,
            0,
            ctypes.byref(out),
            ctypes.byref(out_len),
            ctypes.byref(err),
        )
    )
    message = _take_string(lib, err)
    if status != MECARI_OK:
        _raise_status(status or 2, message, ModelLoadError, "validating the model")
    raw = _take_buffer(lib, out, out_len.value)
    result = json.loads(raw.decode("utf-8"))
    if not isinstance(result, dict):
        raise NativeLibraryError("native model validation output was not an object")
    return result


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


def _decode_tenji_result(raw: bytes, context: str) -> dict[str, Any]:
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AnalysisError(f"{context} returned invalid JSON") from exc
    if not isinstance(result, dict) or not isinstance(result.get("output"), str):
        raise AnalysisError(f"{context} returned an invalid Tenji result")
    edits = result.get("edits")
    if not isinstance(edits, list):
        raise AnalysisError(f"{context} returned invalid edit information")
    # Keep this validation intentionally structural: edit semantics belong to
    # upstream Tenji, while this layer guarantees a stable JSON/Python shape.
    for edit in edits:
        if not isinstance(edit, dict) or not all(
            key in edit
            for key in (
                "has_change",
                "source_index",
                "old_length",
                "destination_index",
                "new_length",
            )
        ):
            raise AnalysisError(f"{context} returned invalid edit information")
        if not isinstance(edit["has_change"], bool) or any(
            not isinstance(edit[key], int) or isinstance(edit[key], bool) or edit[key] < 0
            for key in (
                "source_index",
                "old_length",
                "destination_index",
                "new_length",
            )
        ):
            raise AnalysisError(f"{context} returned invalid edit information")
    prefix = result.get("supported_prefix_bytes")
    if not isinstance(prefix, int) or isinstance(prefix, bool) or prefix < 0:
        raise AnalysisError(f"{context} returned invalid prefix information")
    diagnostics = result.get("diagnostics")
    if diagnostics is not None and not isinstance(diagnostics, str):
        raise AnalysisError(f"{context} returned invalid diagnostics")
    return result


def _rule_tenji_call(fn_name: str, text: str, context: str) -> dict[str, Any]:
    if not has_tenji_api():
        raise NativeLibraryError(
            "the native library is too old for Tenji conversion (needs C ABI v1 minor >= 5)"
        )
    lib = load_library()
    data = _encode(text, context)
    raw = _call_out(lib, getattr(lib, fn_name), (data, len(data)), AnalysisError, context)
    return _decode_tenji_result(raw, context)


def kana_to_tenji(kana: str) -> dict[str, Any]:
    """Convert kana to Unicode Japanese Braille using official Tenji rules."""
    return _rule_tenji_call("mecari_tenji_kana_to_tenji", kana, "kana to Tenji")


def tenji_to_hiragana(tenji: str) -> dict[str, Any]:
    """Convert Unicode Japanese Braille to hiragana using official Tenji rules."""
    return _rule_tenji_call("mecari_tenji_to_hiragana", tenji, "Tenji to hiragana")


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
        self._owner_pid = os.getpid()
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
        if self._owner_pid != os.getpid():
            return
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
        self._check_process()
        return self._closed

    def _check_process(self) -> bool:
        if self._owner_pid == os.getpid():
            return True
        # The child must never destroy a native handle or close a borrowed
        # mmap that belongs to the parent.  Reset the copied gate as well so a
        # lock held by a vanished parent thread cannot deadlock cleanup.
        self._closed = True
        self._handle = None
        self._inflight = 0
        self._keepalive = ()
        self._lock = threading.Lock()
        return False

    def _enter(self) -> ctypes.c_void_p:
        if not self._check_process():
            raise PymecariError(
                "the engine was inherited across a process boundary; "
                "create a new engine in the child"
            )
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the engine is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._destroy(handle)

    def close(self) -> None:
        """Release the native engine (idempotent). Later calls raise PymecariError."""
        if not self._check_process():
            return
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
        except Exception:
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

    @property
    def has_parts_api(self) -> bool:
        return abi_minor_version() >= _MINOR_PARTS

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

    def analyze_ex(
        self,
        text: str,
        input_format: int,
        output_format: int,
        flags: int,
    ) -> bytes:
        """Analyze with explicit upstream ``mecari_analyze_main`` options."""
        if not has_analyze_ex_api():
            raise NativeLibraryError(
                "the native library is too old for analyze_ex (needs C ABI v1 minor >= 6)"
            )
        if input_format == INPUT_LTSV and abi_minor_version() < _MINOR_LTSV:
            raise NativeLibraryError("LTSV input requires C ABI v1 minor >= 9")
        data = _encode(text)
        handle = self._enter()
        try:
            return _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_ex,
                (handle, data, len(data), input_format, output_format, flags),
                AnalysisError,
                "analysis with options",
            )
        finally:
            self._exit()

    def diagnostics(self, text: str, *, max_output_bytes: int = 0) -> dict[str, Any]:
        """Return bounded upstream analyzer diagnostics for an explicit request.

        The native result contains normalization metadata and diagnostic
        sections/messages. It deliberately omits unstable lattice scores and
        candidate probabilities.
        """
        if not has_diagnostics_api():
            raise NativeLibraryError(
                "the native library is too old for diagnostics (needs C ABI v1 minor >= 7)"
            )
        if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int):
            raise TypeError("max_output_bytes must be an integer")
        if max_output_bytes < 0:
            raise ValueError("max_output_bytes must be >= 0")
        data = _encode(text)
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_diagnostics,
                (handle, data, len(data), max_output_bytes),
                AnalysisError,
                "analysis diagnostics",
            )
        finally:
            self._exit()
        result = json.loads(out.decode("utf-8"))
        if not isinstance(result, dict):
            raise AnalysisError("native diagnostics output was not an object")
        return result

    def analyze_nbest(
        self, text: str, nbest_size: int, *, max_output_bytes: int = 0
    ) -> dict[str, Any]:
        """Run the bounded native N-best candidate API."""
        if not has_nbest_api():
            raise NativeLibraryError(
                "the native library is too old for N-best analysis (needs C ABI v1 minor >= 12)"
            )
        if isinstance(nbest_size, bool) or not isinstance(nbest_size, int):
            raise TypeError("nbest_size must be an integer")
        if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int):
            raise TypeError("max_output_bytes must be an integer")
        if nbest_size < 1 or nbest_size > _MAX_NBEST:
            raise ValueError(f"nbest_size must be an integer from 1 through {_MAX_NBEST}")
        if not 0 <= max_output_bytes <= 16 << 20:
            raise ValueError("max_output_bytes must be between 0 and 16 MiB")
        data = _encode(text)
        handle = self._enter()
        try:
            out = _call_out(
                self._lib,
                self._lib.mecari_engine_analyze_nbest_json,
                (handle, data, len(data), nbest_size, max_output_bytes),
                AnalysisError,
                "N-best analysis",
            )
        finally:
            self._exit()
        result = json.loads(out.decode("utf-8"))
        if not isinstance(result, dict):
            raise AnalysisError("native N-best output was not an object")
        return result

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

    def set_cancel_flag(self, cancel: ctypes.c_int32, value: int = 1) -> None:
        """Atomically update a batch cancellation flag when supported."""
        if has_cancel_flag_api():
            self._lib.mecari_cancel_flag_store(ctypes.byref(cancel), int(value))
        else:
            # Compatibility with a pre-v0.5 native library.  Such libraries
            # have no atomic setter and retain the historical ctypes behavior.
            cancel.value = int(value)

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
        self._owner_pid = os.getpid()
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
        self._check_process()
        return self._closed

    def _check_process(self) -> bool:
        if self._owner_pid == os.getpid():
            return True
        self._closed = True
        self._handle = None
        self._inflight = 0
        self._lock = threading.Lock()
        return False

    def _enter(self) -> ctypes.c_void_p:
        if not self._check_process():
            raise PymecariError(
                "the pronunciation aligner was inherited across a process "
                "boundary; create a new aligner in the child"
            )
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the pronunciation aligner is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_pron_aligner_destroy(ctypes.c_void_p(handle))

    def close(self) -> None:
        """Release the native aligner (idempotent)."""
        if not self._check_process():
            return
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
        except Exception:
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


class NativeTenjiAdapter:
    """Own one model-backed Google Tenji converter.

    The native adapter copies and verifies all model buffers during creation.
    Calls are protected by a small lifetime gate: ``close`` waits for calls
    already in flight and never destroys a handle inherited across ``fork``.
    The latter is important for callers that use ``spawn``/``fork`` around
    dataset workers; a child must construct its own adapter.
    """

    def __init__(
        self,
        mecari_model: bytes | bytearray | memoryview,
        whitespace_model: bytes | bytearray | memoryview,
        pron_aligner_model: bytes | bytearray | memoryview | None = None,
        *,
        max_decompressed_bytes: int = 0,
    ) -> None:
        self._handle: int | None = None
        self._closed = True
        self._inflight = 0
        self._owner_pid = os.getpid()
        self._lock = threading.Lock()
        if not has_tenji_api():
            raise NativeLibraryError(
                "the native library is too old for Tenji conversion (needs C ABI v1 minor >= 5)"
            )
        if max_decompressed_bytes < 0:
            raise ValueError("max_decompressed_bytes must be >= 0")
        for name, value in (
            ("mecari_model", mecari_model),
            ("whitespace_model", whitespace_model),
        ):
            if not isinstance(value, bytes | bytearray | memoryview):
                raise TypeError(f"{name} must be bytes, not {type(value).__name__}")
            if len(value) == 0:
                raise ModelLoadError(f"{name} is empty")
        if pron_aligner_model is not None and not isinstance(
            pron_aligner_model, bytes | bytearray | memoryview
        ):
            raise TypeError("pron_aligner_model must be bytes, bytearray, memoryview, or None")
        mecari = bytes(mecari_model)
        whitespace = bytes(whitespace_model)
        aligner = None if pron_aligner_model is None else bytes(pron_aligner_model)
        lib = load_library()
        handle = ctypes.c_void_p()
        err = ctypes.c_void_p()
        status = int(
            lib.mecari_tenji_create(
                mecari,
                len(mecari),
                whitespace,
                len(whitespace),
                aligner,
                0 if aligner is None else len(aligner),
                max_decompressed_bytes,
                ctypes.byref(handle),
                ctypes.byref(err),
            )
        )
        message = _take_string(lib, err)
        if status != MECARI_OK or not handle.value:
            if handle.value:
                lib.mecari_tenji_destroy(handle)
            _raise_status(status or 2, message, ModelLoadError, "loading Tenji models")
        self._lib = lib
        self._handle = handle.value
        self._closed = False

    def _check_process(self) -> bool:
        if self._owner_pid == os.getpid():
            return True
        # Never call a destructor in a child for a pointer owned by the parent.
        self._closed = True
        self._handle = None
        self._inflight = 0
        return False

    @property
    def closed(self) -> bool:
        return self._closed

    def _enter(self) -> ctypes.c_void_p:
        if not self._check_process():
            raise PymecariError(
                "the Tenji adapter was inherited across a process boundary; "
                "create a new adapter in the child"
            )
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the Tenji adapter is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_tenji_destroy(ctypes.c_void_p(handle))

    def close(self) -> None:
        """Release the adapter, waiting for in-flight calls; idempotent."""
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_tenji_destroy(ctypes.c_void_p(handle))

    def __del__(self) -> None:
        if getattr(self, "_handle", None) is None:
            return
        try:  # noqa: SIM105 - interpreter shutdown
            self.close()
        except Exception:
            pass

    def _convert(self, fn_name: str, text: str, context: str) -> dict[str, Any]:
        data = _encode(text, "text")
        handle = self._enter()
        try:
            raw = _call_out(
                self._lib,
                getattr(self._lib, fn_name),
                (handle, data, len(data)),
                AnalysisError,
                context,
            )
        finally:
            self._exit()
        return _decode_tenji_result(raw, context)

    def japanese_to_kana(self, text: str) -> dict[str, Any]:
        """Convert Japanese text to Tenji-compatible spaced kana."""
        return self._convert("mecari_tenji_japanese_to_kana", text, "Japanese to Tenji kana")

    def japanese_to_tenji(self, text: str) -> dict[str, Any]:
        """Convert Japanese text to Unicode Japanese Braille."""
        return self._convert("mecari_tenji_japanese_to_tenji", text, "Japanese to Tenji")

    def kana_to_tenji(self, kana: str) -> dict[str, Any]:
        """Apply model-free official Tenji rules to kana."""
        return kana_to_tenji(kana)

    def tenji_to_hiragana(self, tenji: str) -> dict[str, Any]:
        """Convert Unicode Japanese Braille to hiragana."""
        return tenji_to_hiragana(tenji)


class NativeForeignToKanaAdapter:
    """Own a standalone, verified Mecari foreign-to-kana model."""

    def __init__(self, model: bytes, *, max_decompressed_bytes: int = 0) -> None:
        if not isinstance(model, bytes):
            raise TypeError(f"model must be bytes, not {type(model).__name__}")
        if not model:
            raise ModelLoadError("foreign_to_kana model is empty")
        if isinstance(max_decompressed_bytes, bool) or max_decompressed_bytes < 0:
            raise ValueError("max_decompressed_bytes must be >= 0")
        if not has_standalone_foreign_api():
            raise NativeLibraryError(
                "the native library is too old for standalone foreign_to_kana "
                "(needs C ABI v1 minor >= 6)"
            )
        self._owner_pid = os.getpid()
        self._lock = threading.Lock()
        self._inflight = 0
        self._closed = True
        lib = load_library()
        handle = ctypes.c_void_p()
        err = ctypes.c_void_p()
        status = int(
            lib.mecari_foreign_to_kana_create(
                model,
                len(model),
                max_decompressed_bytes,
                ctypes.byref(handle),
                ctypes.byref(err),
            )
        )
        message = _take_string(lib, err)
        if status != MECARI_OK or not handle.value:
            _raise_status(status or 2, message, ModelLoadError, "loading foreign_to_kana model")
        self._lib = lib
        self._handle = handle.value
        self._closed = False

    def _check_process(self) -> bool:
        if self._owner_pid == os.getpid():
            return True
        self._closed = True
        self._handle = None
        self._inflight = 0
        return False

    @property
    def closed(self) -> bool:
        return self._closed

    def _enter(self) -> ctypes.c_void_p:
        if not self._check_process():
            raise PymecariError(
                "the foreign adapter was inherited across a process boundary; "
                "create a new adapter in the child"
            )
        with self._lock:
            if self._closed or self._handle is None:
                raise PymecariError("the foreign adapter is closed")
            self._inflight += 1
            return ctypes.c_void_p(self._handle)

    def _exit(self) -> None:
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            self._inflight -= 1
            if self._closed and self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_foreign_to_kana_destroy(ctypes.c_void_p(handle))

    def close(self) -> None:
        if not self._check_process():
            return
        handle: int | None = None
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._inflight == 0:
                handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.mecari_foreign_to_kana_destroy(ctypes.c_void_p(handle))

    def __enter__(self) -> NativeForeignToKanaAdapter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        if getattr(self, "_handle", None) is None:
            return
        try:  # noqa: SIM105 - contextlib may be gone at interpreter shutdown
            self.close()
        except Exception:
            pass

    def convert(self, text: str) -> list[dict[str, Any]]:
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        data = _encode(text, "text")
        handle = self._enter()
        try:
            raw = _call_out(
                self._lib,
                self._lib.mecari_foreign_to_kana_convert,
                (handle, data, len(data)),
                AnalysisError,
                "standalone foreign_to_kana",
            )
        finally:
            self._exit()
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("surface"), str)
            or (item.get("pron") is not None and not isinstance(item.get("pron"), str))
            for item in value
        ):
            raise AnalysisError("native foreign_to_kana returned an invalid result")
        return value
