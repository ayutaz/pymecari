"""Exception hierarchy of pymecari.

::

    PymecariError
    ├── NativeLibraryError
    ├── ModelError
    │   ├── ModelNotFoundError
    │   ├── ModelDownloadError
    │   ├── ModelIntegrityError
    │   └── ModelLoadError
    └── AnalysisError
"""

from __future__ import annotations

__all__ = [
    "AnalysisError",
    "ModelDownloadError",
    "ModelError",
    "ModelIntegrityError",
    "ModelLoadError",
    "ModelNotFoundError",
    "NativeLibraryError",
    "PymecariError",
]


class PymecariError(Exception):
    """Base class of every error raised by pymecari.

    ``status`` holds the native status code (absl::StatusCode numbering) when
    the error originates from the native library, otherwise ``None``.
    """

    def __init__(self, message: str = "", *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class NativeLibraryError(PymecariError):
    """The native library could not be found, loaded, or is ABI-incompatible."""


class ModelError(PymecariError):
    """Base class of model related errors."""


class ModelNotFoundError(ModelError, FileNotFoundError):
    """The model is not cached and could not (or must not) be downloaded."""


class ModelDownloadError(ModelError):
    """Downloading the model failed (network error, HTTP error, size limit...)."""


class ModelIntegrityError(ModelError):
    """The model file does not match its expected size or SHA-256."""


class ModelLoadError(ModelError):
    """The native engine rejected the model bytes (corrupted/unsupported)."""


class AnalysisError(PymecariError):
    """Analysis of a text failed (e.g. invalid input)."""
