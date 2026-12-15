"""The :class:`Analyzer` class."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from . import _native, models
from ._convert import build_result
from .errors import ModelNotFoundError, PymecariError
from .types import AccentPhrase, AnalysisResult, ModelInfo

__all__ = ["Analyzer"]


class _Engine(Protocol):
    """What :class:`Analyzer` needs from an engine (NativeEngine or a test fake)."""

    def info(self) -> dict[str, Any]: ...
    def analyze(self, text: str) -> dict[str, Any]: ...
    def close(self) -> None: ...


@lru_cache(maxsize=65536)
def _cached_split_moras(pron: str) -> tuple[str, ...]:
    return tuple(_native.split_moras(pron))


_HIRA_START, _HIRA_END, _KATA_SHIFT = 0x3041, 0x3096, 0x60


def _to_katakana(text: str) -> str:
    return "".join(
        chr(ord(c) + _KATA_SHIFT) if _HIRA_START <= ord(c) <= _HIRA_END else c for c in text
    )


def _model_name_from_path(path: Path) -> str:
    name = path.name
    for suffix in (".bin.xz", ".bin"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.removeprefix("mecari_")


def _default_num_threads(n_items: int) -> int:
    cpus = os.process_cpu_count() if hasattr(os, "process_cpu_count") else os.cpu_count()
    return max(1, min(32, cpus or 1, n_items))


class Analyzer:
    """Mecari analyzer bound to one model.

    ``model`` is a model name (``"readings"``, ``"readings_pitch"``, ``"prons"``,
    ``"prons_pitch"``, ``"tenji"``; ``"mecari_prons_pitch[.bin.xz]"`` also works).
    The model is downloaded on first use unless ``offline`` (or
    ``PYMECARI_OFFLINE=1``). ``model_path`` loads a local ``.bin.xz``/``.bin``
    file instead (no download, no checksum).

    Thread-safe: :meth:`analyze` may be called from many threads at once, and
    :meth:`analyze_batch` uses a thread pool (the native call releases the GIL).
    Use as a context manager or call :meth:`close` to free the model memory.
    """

    def __init__(
        self,
        model: str = "prons_pitch",
        *,
        model_path: str | os.PathLike[str] | None = None,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None:
        self._engine: _Engine | None = None
        if model_path is None:
            spec = models.resolve_model(model)
            path = models.ensure_model(spec, offline=offline)
            name, sha256 = spec.name, spec.sha256
        else:
            path = Path(model_path)
            if not path.is_file():
                raise ModelNotFoundError(f"model file not found: {path}")
            name, sha256 = _model_name_from_path(path), None
        data = path.read_bytes()
        engine = _native.NativeEngine(data, max_decompressed_bytes=max_decompressed_bytes)
        del data
        self._init_from_engine(engine, name=name, sha256=sha256, path=str(path))

    @classmethod
    def _from_engine(
        cls,
        engine: _Engine,
        *,
        name: str = "custom",
        sha256: str | None = None,
        path: str | None = None,
        split_moras: Callable[[str], Sequence[str]] | None = None,
    ) -> Analyzer:
        """Build an analyzer around an existing engine (used by tests)."""
        self = cls.__new__(cls)
        self._engine = None
        self._init_from_engine(engine, name=name, sha256=sha256, path=path, split_moras=split_moras)
        return self

    def _init_from_engine(
        self,
        engine: _Engine,
        *,
        name: str,
        sha256: str | None,
        path: str | None,
        split_moras: Callable[[str], Sequence[str]] | None = None,
    ) -> None:
        self._engine = engine
        self._split_moras: Callable[[str], Sequence[str]] = split_moras or _cached_split_moras
        info = engine.info()
        self._model_info = ModelInfo(
            name=name,
            release=models.MODEL_RELEASE,
            sha256=sha256,
            path=path,
            pron_type=str(info.get("pron_type", "unknown")),
            has_pitch_accent=bool(info.get("has_pitch_accent", False)),
        )

    # -- lifetime -----------------------------------------------------------------

    @property
    def model_info(self) -> ModelInfo:
        return self._model_info

    @property
    def closed(self) -> bool:
        return self._engine is None

    def close(self) -> None:
        """Release the model (idempotent). In-flight analyses finish first."""
        engine, self._engine = self._engine, None
        if engine is not None:
            engine.close()

    def __enter__(self) -> Analyzer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        try:  # noqa: SIM105 - contextlib may be gone at interpreter shutdown
            self.close()
        except Exception:  # pragma: no cover - interpreter shutdown
            pass

    def __repr__(self) -> str:
        state = "closed" if self.closed else "open"
        return f"Analyzer(model={self._model_info.name!r}, {state})"

    # -- analysis -----------------------------------------------------------------

    def analyze(self, text: str) -> AnalysisResult:
        """Analyze ``text`` (any length; newlines are fine)."""
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        raw = engine.analyze(text)
        return build_result(raw, text, self._model_info, self._split_moras)

    def analyze_batch(
        self, texts: Iterable[str], *, num_threads: int | None = None
    ) -> list[AnalysisResult]:
        """Analyze many texts in parallel; results are in input order.

        ``num_threads=None`` uses the number of usable CPUs (at most 32);
        ``1`` runs sequentially in the calling thread.
        """
        items = list(texts)
        for i, t in enumerate(items):
            if not isinstance(t, str):
                raise TypeError(f"texts[{i}] must be str, not {type(t).__name__}")
        if num_threads is None:
            num_threads = _default_num_threads(len(items))
        elif isinstance(num_threads, bool) or not isinstance(num_threads, int) or num_threads < 1:
            raise ValueError(f"num_threads must be a positive int, got {num_threads!r}")
        num_threads = min(num_threads, max(1, len(items)))
        if num_threads == 1:
            return [self.analyze(t) for t in items]
        with ThreadPoolExecutor(max_workers=num_threads, thread_name_prefix="pymecari") as pool:
            return list(pool.map(self.analyze, items))

    # -- shortcuts ------------------------------------------------------------------

    def reading(self, text: str) -> str:
        """Hiragana reading/pronunciation of ``text`` (depends on the model type)."""
        return self.analyze(text).pron

    def pronunciation(self, text: str) -> str:
        """Same as :meth:`reading`; meaningful with a ``prons`` model."""
        return self.analyze(text).pron

    def accent(self, text: str) -> list[AccentPhrase]:
        """Accent phrases of ``text`` (empty for models without pitch accent)."""
        return list(self.analyze(text).accent_phrases)

    def g2p(self, text: str, *, kana: bool = False) -> list[str]:
        """Phonemes of ``text`` (:func:`pymecari.phonemes.to_phonemes`).

        With ``kana=True``, returns katakana moras instead.
        """
        result = self.analyze(text)
        if kana:
            return [_to_katakana(m) for m in result.moras]
        from .phonemes import to_phonemes  # noqa: PLC0415 - optional, keeps import light

        return list(to_phonemes(result))


# --------------------------------------------------------------------------- shared analyzers

_shared: dict[str, Analyzer] = {}
_shared_lock = threading.Lock()


def get_shared_analyzer(model: str) -> Analyzer:
    """Process-wide analyzer per model, created lazily (thread-safe)."""
    name = models.resolve_model(model).name
    analyzer = _shared.get(name)
    if analyzer is not None and not analyzer.closed:
        return analyzer
    with _shared_lock:
        analyzer = _shared.get(name)
        if analyzer is None or analyzer.closed:
            analyzer = Analyzer(name)
            _shared[name] = analyzer
        return analyzer


def close_shared_analyzers() -> None:
    """Close every shared analyzer (frees model memory)."""
    with _shared_lock:
        items = list(_shared.values())
        _shared.clear()
    for analyzer in items:
        analyzer.close()
