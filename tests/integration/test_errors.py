"""Error handling with the real native library."""

from __future__ import annotations

import lzma
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer

# The smallest official model keeps the load cost of these tests low.
SMALL_MODEL = "prons"


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _assert_model_load_error(path: Path) -> None:
    from pymecari import Analyzer
    from pymecari.errors import ModelLoadError

    with pytest.raises(ModelLoadError):
        Analyzer(SMALL_MODEL, model_path=path)


def test_random_bytes_model(tmp_path: Path) -> None:
    _assert_model_load_error(_write(tmp_path, "random.bin", os.urandom(64 * 1024)))


def test_random_bytes_xz_suffix(tmp_path: Path) -> None:
    _assert_model_load_error(_write(tmp_path, "random.bin.xz", os.urandom(64 * 1024)))


def test_empty_model(tmp_path: Path) -> None:
    _assert_model_load_error(_write(tmp_path, "empty.bin", b""))


def test_xz_magic_then_garbage(tmp_path: Path) -> None:
    data = b"\xfd7zXZ\x00" + os.urandom(4096)
    _assert_model_load_error(_write(tmp_path, "garbage.bin.xz", data))


@pytest.mark.model(SMALL_MODEL)
def test_truncated_xz_model(tmp_path: Path) -> None:
    from pymecari import models

    # Current releases publish raw .bin files.  Build a temporary legacy XZ
    # artifact so this still exercises the native XZ decoder's truncation path.
    real = models.model_path(SMALL_MODEL)
    compressed = tmp_path / "full.bin.xz"
    with real.open("rb") as source, lzma.open(compressed, "wb") as target:
        while chunk := source.read(1 << 20):
            target.write(chunk)
    with compressed.open("rb") as f:
        head = f.read(1024 * 1024)
    assert head.startswith(b"\xfd7zXZ\x00")
    _assert_model_load_error(_write(tmp_path, "truncated.bin.xz", head))


def test_missing_model_path(tmp_path: Path) -> None:
    from pymecari import Analyzer
    from pymecari.errors import ModelNotFoundError

    with pytest.raises(ModelNotFoundError):
        Analyzer(SMALL_MODEL, model_path=tmp_path / "does-not-exist.bin.xz")


def test_errors_are_pymecari_errors(tmp_path: Path) -> None:
    from pymecari import Analyzer
    from pymecari.errors import ModelError, PymecariError

    with pytest.raises(PymecariError) as excinfo:
        Analyzer(SMALL_MODEL, model_path=_write(tmp_path, "x.bin", b"not a model"))
    assert isinstance(excinfo.value, ModelError)
    assert str(excinfo.value)


@pytest.mark.parametrize("name", ["", "nonexistent", "PRONS_PITCH ", "../prons_pitch", "tenji2"])
def test_invalid_model_name(name: str) -> None:
    from pymecari import Analyzer

    with pytest.raises(ValueError):  # noqa: PT011 (message is not part of the contract)
        Analyzer(name)


def test_invalid_model_name_module_function() -> None:
    import pymecari

    with pytest.raises(ValueError):  # noqa: PT011 (message is not part of the contract)
        pymecari.analyze("今日", model="nonexistent")


@pytest.mark.model(SMALL_MODEL)
def test_analyze_after_close() -> None:
    from pymecari import Analyzer
    from pymecari.errors import PymecariError

    analyzer = Analyzer(SMALL_MODEL)
    assert analyzer.analyze("今日").tokens
    analyzer.close()
    analyzer.close()  # idempotent
    with pytest.raises(PymecariError):
        analyzer.analyze("今日")
    with pytest.raises(PymecariError):
        analyzer.analyze_batch(["今日", "明日"])


@pytest.mark.model(SMALL_MODEL)
def test_context_manager_closes() -> None:
    from pymecari import Analyzer
    from pymecari.errors import PymecariError

    with Analyzer(SMALL_MODEL) as analyzer:
        assert analyzer.analyze("今日").tokens
    with pytest.raises(PymecariError):
        analyzer.analyze("今日")


@pytest.mark.model(SMALL_MODEL)
def test_lone_surrogate_is_rejected(get_analyzer: Callable[[str], Analyzer]) -> None:
    """A str that is not encodable as UTF-8 raises, without crashing."""
    from pymecari.errors import PymecariError

    with pytest.raises((PymecariError, ValueError)):
        get_analyzer(SMALL_MODEL).analyze("今日\ud800は")
