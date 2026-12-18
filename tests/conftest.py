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
``PYMECARI_TEST_REQUIRE_ARROW=1``
    Fail (instead of deselecting the ``arrow`` / ``zstd`` tests) when pyarrow or
    zstd support is missing. CI sets it where it installs them.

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
``arrow`` / ``zstd``
    Needs pyarrow / zstd support (``compression.zstd`` or ``zstandard``), which are
    optional dependencies without a wheel for every interpreter (pyarrow: none for
    free-threaded 3.13t or Windows ARM64). Without them these tests are deselected,
    not skipped, so that CI's no-skip rule is not broken where they cannot run.

Every test under an ``integration`` directory gets ``native`` and ``model``
automatically.
"""

from __future__ import annotations

import importlib.util
import os
from functools import cache

import pytest

ALLOW_DOWNLOAD_ENV = "PYMECARI_TEST_ALLOW_DOWNLOAD"
REQUIRE_ARROW_ENV = "PYMECARI_TEST_REQUIRE_ARROW"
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
    config.addinivalue_line("markers", "arrow: needs pyarrow (deselected without it)")
    config.addinivalue_line("markers", "zstd: needs zstd support (deselected without it)")


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # a parent package is missing
        return False


@cache
def _missing_optional() -> dict[str, str]:
    """Optional-dependency markers whose dependency is missing, with the reason."""
    missing: dict[str, str] = {}
    if not _module_available("pyarrow"):
        missing["arrow"] = "pyarrow is not installed"
    if not (_module_available("compression.zstd") or _module_available("zstandard")):
        missing["zstd"] = "neither compression.zstd (Python 3.14+) nor zstandard is available"
    return missing


def pytest_report_header(config: pytest.Config) -> str | None:
    missing = _missing_optional()
    if not missing:
        return None
    return "deselected optional tests: " + "; ".join(
        f"{marker} ({reason})" for marker, reason in missing.items()
    )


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


def _deselect_optional(config: pytest.Config, items: list[pytest.Item]) -> None:
    missing = _missing_optional()
    if not missing:
        return
    if os.environ.get(REQUIRE_ARROW_ENV, "") == "1":
        raise pytest.UsageError(
            f"{REQUIRE_ARROW_ENV}=1 but optional test dependencies are missing: "
            + "; ".join(missing.values())
        )
    keep: list[pytest.Item] = []
    dropped: list[pytest.Item] = []
    for item in items:
        if any(item.get_closest_marker(marker) is not None for marker in missing):
            dropped.append(item)
        else:
            keep.append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = keep


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    _deselect_optional(config, items)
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
