"""Shared pytest configuration: marker registration and skip decisions.

Only markers and skip logic live here. Fixtures for unit tests live in
``tests/unit/conftest.py`` and fixtures for integration tests in
``tests/integration/conftest.py``.

The test tree must not depend on the source tree (CI copies ``tests/`` next to
an installed wheel), so everything is resolved through ``import pymecari`` and
environment variables:

``PYMECARI_NATIVE_LIB``
    Overrides the native library location (handled by ``pymecari._native``).
``PYMECARI_CACHE_DIR``
    Where the models are cached (handled by ``pymecari.models``).
``PYMECARI_TEST_ALLOW_DOWNLOAD=1``
    Do not skip tests whose model is missing; let pymecari download it.

Markers:

``native``
    Needs the native library. Skipped when ``pymecari`` cannot be imported or
    ``pymecari._native.load_library()`` fails.
``model(*names)``
    Needs the given models (default: the model of the parametrized
    ``model_name`` argument, else ``prons_pitch``). Skipped when a model is not
    cached and downloading is not allowed.
``slow``
    Slow test (deselect with ``-m "not slow"``).

Every test under an ``integration`` directory gets ``native`` and ``model``
automatically.
"""

from __future__ import annotations

import os
from functools import cache

import pytest

ALLOW_DOWNLOAD_ENV = "PYMECARI_TEST_ALLOW_DOWNLOAD"
DEFAULT_MODEL = "prons_pitch"


def download_allowed() -> bool:
    return os.environ.get(ALLOW_DOWNLOAD_ENV, "") == "1"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "native: needs the pymecari native library")
    config.addinivalue_line(
        "markers",
        "model(*names): needs the given pymecari models (cached, or "
        f"{ALLOW_DOWNLOAD_ENV}=1 to allow downloading)",
    )
    config.addinivalue_line("markers", "slow: slow test")


@cache
def _native_unavailable_reason() -> str | None:
    """Returns why the native library is unusable, or None when it loads."""
    try:
        import pymecari  # noqa: F401
    except Exception as exc:  # incomplete package, broken install, ...
        return f"cannot import pymecari: {type(exc).__name__}: {exc}"
    try:
        from pymecari import _native

        _native.load_library()
    except Exception as exc:  # NativeLibraryError, OSError, AttributeError, ...
        return (
            f"pymecari native library unavailable ({type(exc).__name__}: {exc}); "
            "build it or set PYMECARI_NATIVE_LIB"
        )
    return None


@cache
def _model_unavailable_reason(name: str) -> str | None:
    """Returns why model ``name`` is unusable, or None when it can be used."""
    try:
        from pymecari import models
    except Exception as exc:
        return f"cannot import pymecari.models: {type(exc).__name__}: {exc}"
    if download_allowed():
        return None
    try:
        cached = models.is_cached(name)
    except Exception as exc:
        return f"pymecari.models.is_cached({name!r}) failed: {type(exc).__name__}: {exc}"
    if cached:
        return None
    try:
        where = str(models.model_path(name))
    except Exception:
        where = "<unknown>"
    return (
        f"model {name!r} is not cached (expected at {where}); set PYMECARI_CACHE_DIR "
        f"or {ALLOW_DOWNLOAD_ENV}=1"
    )


def _required_models(item: pytest.Item) -> list[str]:
    names: list[str] = []
    for marker in item.iter_markers("model"):
        names.extend(str(arg) for arg in marker.args)
    if not names:
        callspec = getattr(item, "callspec", None)
        param = callspec.params.get("model_name") if callspec is not None else None
        names.append(str(param) if param is not None else DEFAULT_MODEL)
    return list(dict.fromkeys(names))


def _is_integration(item: pytest.Item) -> bool:
    return "integration" in item.path.parts


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if _is_integration(item):
            item.add_marker(pytest.mark.native)
            item.add_marker(pytest.mark.model)

        if item.get_closest_marker("native") is not None or (
            item.get_closest_marker("model") is not None
        ):
            reason = _native_unavailable_reason()
            if reason is not None:
                item.add_marker(pytest.mark.skip(reason=reason))
                continue

        if item.get_closest_marker("model") is not None:
            for name in _required_models(item):
                reason = _model_unavailable_reason(name)
                if reason is not None:
                    item.add_marker(pytest.mark.skip(reason=reason))
                    break
