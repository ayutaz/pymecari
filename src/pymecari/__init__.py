"""pymecari: unofficial Python bindings for Google Mecari.

Japanese readings, pronunciations and pitch accents from the official Mecari
C++ core, called in-process through a small C ABI. Not an official Google
product.

>>> import pymecari
>>> pymecari.pronunciation("今日はいい天気です")  # doctest: +SKIP
'きょーわいいてんきです'
"""

from __future__ import annotations

from . import errors, models, types
from ._markup import UserDictionary
from ._native import count_moras, normalize, split_moras
from .aligner import PronAligner
from .analyzer import Analyzer, close_shared_analyzers, get_shared_analyzer
from .errors import (
    AnalysisError,
    ModelDownloadError,
    ModelError,
    ModelIntegrityError,
    ModelLoadError,
    ModelNotFoundError,
    NativeLibraryError,
    PymecariError,
)
from .models import MODEL_RELEASE, MODELS, cache_dir, download_model, model_path
from .types import (
    AccentPhrase,
    AnalysisResult,
    ModelInfo,
    PronAlignment,
    PronPart,
    ReadingOverride,
    Token,
)

try:
    from ._version import __version__
except ImportError:  # pragma: no cover - not built by setuptools-scm
    try:
        from importlib.metadata import version as _version

        __version__ = _version("pymecari")
    except Exception:
        __version__ = "0.0.0"

__all__ = [
    "MODELS",
    "MODEL_RELEASE",
    "AccentPhrase",
    "AnalysisError",
    "AnalysisResult",
    "Analyzer",
    "ModelDownloadError",
    "ModelError",
    "ModelInfo",
    "ModelIntegrityError",
    "ModelLoadError",
    "ModelNotFoundError",
    "NativeLibraryError",
    "PronAligner",
    "PronAlignment",
    "PronPart",
    "PymecariError",
    "ReadingOverride",
    "Token",
    "UserDictionary",
    "__version__",
    "accent",
    "analyze",
    "cache_dir",
    "close_shared_analyzers",
    "count_moras",
    "download_model",
    "errors",
    "g2p",
    "model_path",
    "models",
    "normalize",
    "pronunciation",
    "reading",
    "split_moras",
    "types",
]


def reading(text: str) -> str:
    """Hiragana reading of ``text`` (model ``readings``), e.g. ``きょうは``."""
    return get_shared_analyzer("readings").analyze(text).pron


def pronunciation(text: str) -> str:
    """Hiragana pronunciation of ``text`` (model ``prons``), e.g. ``きょーわ``."""
    return get_shared_analyzer("prons").analyze(text).pron


def accent(text: str) -> list[AccentPhrase]:
    """Accent phrases of ``text`` (model ``prons_pitch``)."""
    return list(get_shared_analyzer("prons_pitch").analyze(text).accent_phrases)


def g2p(text: str, *, kana: bool = False) -> list[str]:
    """Phonemes of ``text`` (model ``prons_pitch``); katakana moras with ``kana=True``."""
    return get_shared_analyzer("prons_pitch").g2p(text, kana=kana)


def analyze(text: str, *, model: str = "prons_pitch") -> AnalysisResult:
    """Full structured analysis of ``text`` with a shared analyzer for ``model``."""
    return get_shared_analyzer(model).analyze(text)
