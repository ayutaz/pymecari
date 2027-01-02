"""pymecari: unofficial Python bindings for Google Mecari.

Japanese readings, pronunciations and pitch accents from the official Mecari
C++ core, called in-process through a small C ABI. Not an official Google
product.

>>> import pymecari
>>> pymecari.pronunciation("今日はいい天気です")  # doctest: +SKIP
'きょーわいいてんきです'
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from . import errors, models, review, review_index, types
from ._context import ContextDictionary, ContextMatch, ContextRule
from ._markup import UserDictionary
from ._native import count_moras, normalize, split_moras
from .aligner import PronAligner
from .analyzer import Analyzer, close_shared_analyzers, get_shared_analyzer
from .candidates import AmbiguityReport, AmbiguitySpan, AnalysisCandidate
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
from .foreign import ForeignToKanaConverter
from .ipa import to_ipa
from .mapping import AnalysisMapping, map_analysis
from .models import MODEL_RELEASE, MODELS, cache_dir, download_model, model_path, validate_model
from .ruby import (
    MarkupOverrides,
    analyze_ruby,
    analyze_ssml,
    parse_ruby,
    parse_ssml,
    to_reading_text,
    to_ruby,
)
from .tenji import EditSpan, TenjiConverter, TenjiResult, kana_to_tenji, tenji_to_hiragana
from .training_kit import (
    TrainingKitError,
    TrainingKitIntegrityError,
    TrainingKitUnavailable,
    TrainingKitUnsupportedPlatform,
    download_training_kit,
    ensure_training_kit,
    install_training_kit,
)
from .training_kit import is_supported_platform as training_kit_supported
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
    "AmbiguityReport",
    "AmbiguitySpan",
    "AnalysisCandidate",
    "AnalysisError",
    "AnalysisMapping",
    "AnalysisResult",
    "Analyzer",
    "ContextDictionary",
    "ContextMatch",
    "ContextRule",
    "EditSpan",
    "ForeignToKanaConverter",
    "MarkupOverrides",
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
    "TenjiConverter",
    "TenjiResult",
    "Token",
    "TrainingKitError",
    "TrainingKitIntegrityError",
    "TrainingKitUnavailable",
    "TrainingKitUnsupportedPlatform",
    "UserDictionary",
    "__version__",
    "accent",
    "analyze",
    "analyze_ruby",
    "analyze_ssml",
    "cache_dir",
    "close_shared_analyzers",
    "count_moras",
    "download_model",
    "download_training_kit",
    "ensure_training_kit",
    "errors",
    "g2p",
    "get_shared_analyzer",
    "install_training_kit",
    "kana_to_tenji",
    "map_analysis",
    "model_path",
    "models",
    "normalize",
    "parse_ruby",
    "parse_ssml",
    "pronunciation",
    "reading",
    "review",
    "review_index",
    "split_moras",
    "tenji_to_hiragana",
    "to_ipa",
    "to_reading_text",
    "to_ruby",
    "training_kit_supported",
    "types",
    "validate_model",
]


_T = TypeVar("_T")
# Retries when another thread's close_shared_analyzers() closed the analyzer between
# getting it and calling it. Each retry gets a newly created analyzer, so this only runs
# out when the analyzers are closed again and again (a slow machine creating them about
# as fast as another thread closes them: 3 attempts were not enough on a CI runner).
_SHARED_ATTEMPTS = 100


def _with_shared(model: str, call: Callable[[Analyzer], _T]) -> _T:
    """``call(shared analyzer for model)``; if :func:`close_shared_analyzers` closed that
    analyzer while the call was starting (another thread), retry with a new one."""
    for attempt in range(_SHARED_ATTEMPTS):
        analyzer = get_shared_analyzer(model)
        try:
            return call(analyzer)
        except PymecariError:
            if not analyzer.closed or attempt == _SHARED_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def reading(text: str) -> str:
    """Hiragana reading of ``text`` (model ``readings``), e.g. ``きょうは``."""
    return _with_shared("readings", lambda a: a.reading(text))


def pronunciation(text: str) -> str:
    """Hiragana pronunciation of ``text`` (model ``prons``), e.g. ``きょーわ``."""
    return _with_shared("prons", lambda a: a.pronunciation(text))


def accent(text: str) -> list[AccentPhrase]:
    """Accent phrases of ``text`` (model ``prons_pitch``)."""
    return _with_shared("prons_pitch", lambda a: list(a.analyze(text).accent_phrases))


def g2p(text: str, *, kana: bool = False) -> list[str]:
    """Phonemes of ``text`` (model ``prons_pitch``); katakana moras with ``kana=True``."""
    return _with_shared("prons_pitch", lambda a: a.g2p(text, kana=kana))


def analyze(text: str, *, model: str = "prons_pitch") -> AnalysisResult:
    """Full structured analysis of ``text`` with a shared analyzer for ``model``."""
    return _with_shared(model, lambda a: a.analyze(text))
