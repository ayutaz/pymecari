"""Memory-mapped loading of the uncompressed model (ABI v1 minor >= 2)."""

from __future__ import annotations

import lzma
import shutil
from pathlib import Path
from typing import Any

import pytest

from pymecari.models import MODELS

TEXTS = [
    "今日はいい天気です。",
    "東京都千代田区丸の内1-1-1",
    "Pythonでmecariを使う😀",
    "",
    "㈱ＡＢＣの½は㍻ｶﾞｷﾞ",
    "吾輩は猫である。名前はまだ無い。" * 10,
]


def _plain(results: list[Any]) -> list[dict[str, Any]]:
    """Results without ``model`` (its ``path`` names the file that was loaded)."""
    out = []
    for r in results:
        d = r.to_dict()
        d.pop("model", None)
        out.append(d)
    return out


def _write_xz(source: Path, destination: Path) -> Path:
    """Create a temporary legacy XZ artifact from a verified raw model."""
    with source.open("rb") as source_file, lzma.open(destination, "wb") as destination_file:
        shutil.copyfileobj(source_file, destination_file)
    return destination


@pytest.fixture
def needs_no_copy() -> None:
    from pymecari import _native

    if not _native.has_no_copy_create():
        pytest.skip("native library without mecari_engine_create_ex (ABI minor < 2)")


@pytest.fixture
def private_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A cache dir holding only a copy of the verified prons .bin.xz."""
    from pymecari import models

    src = models.ensure_model("prons", offline=True)
    root = tmp_path / "cache"
    dest = root / "models" / models.MODEL_RELEASE
    dest.mkdir(parents=True)
    shutil.copy2(src, dest / src.name)
    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(root))
    return dest


@pytest.mark.usefixtures("needs_no_copy")
def test_mmap_equals_raw_and_legacy_xz(
    private_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pymecari import Analyzer

    monkeypatch.setenv("PYMECARI_MMAP", "0")
    with Analyzer("prons") as a:
        assert a.model_info.path is not None
        assert a.model_info.path.endswith(".bin")
        want = [a.analyze(t) for t in TEXTS]

    monkeypatch.delenv("PYMECARI_MMAP")
    with Analyzer("prons") as a:  # creates the .bin, then maps it
        assert a.model_info.path == str(private_cache / "mecari_prons.bin")
        assert _plain([a.analyze(t) for t in TEXTS]) == _plain(want)
        assert _plain(a.analyze_batch(TEXTS, num_threads=3)) == _plain(want)
    assert (private_cache / "mecari_prons.bin").stat().st_size == MODELS["prons"].size
    with Analyzer("prons") as a:  # reuses it
        assert _plain([a.analyze(t) for t in TEXTS]) == _plain(want)

    # Keep explicit coverage for the historical compressed model format.
    legacy_xz = _write_xz(private_cache / "mecari_prons.bin", private_cache / "legacy_prons.bin.xz")
    with Analyzer(model_path=legacy_xz) as a:
        assert a.model_info.path == str(legacy_xz)
        assert _plain([a.analyze(t) for t in TEXTS]) == _plain(want)


@pytest.mark.usefixtures("needs_no_copy")
def test_corrupted_raw_bin_is_rejected(private_cache: Path) -> None:
    from pymecari import Analyzer
    from pymecari.errors import ModelIntegrityError

    bad = private_cache / "mecari_prons.bin"
    bad.write_bytes(b"\0" * MODELS["prons"].size)  # right size, wrong content
    with pytest.raises(ModelIntegrityError):
        Analyzer("prons", offline=True)
    assert bad.exists()


@pytest.mark.usefixtures("needs_no_copy")
def test_offline_with_only_raw_bin(private_cache: Path) -> None:
    from pymecari import Analyzer
    from pymecari.errors import ModelNotFoundError

    with Analyzer("prons", offline=True):
        pass
    (private_cache / "mecari_prons.bin").unlink()
    with pytest.raises(ModelNotFoundError):
        Analyzer("prons", offline=True)


@pytest.mark.usefixtures("needs_no_copy")
def test_model_path_raw_bin_is_mapped(private_cache: Path, tmp_path: Path) -> None:
    from pymecari import Analyzer, models

    path = models.ensure_model_bin("prons", offline=True)
    assert path is not None
    raw = tmp_path / "custom.bin"
    shutil.copy2(path, raw)
    legacy_xz = _write_xz(path, private_cache / "legacy_prons.bin.xz")
    a = Analyzer(model_path=raw)
    b = Analyzer(model_path=legacy_xz)
    assert _plain([a.analyze(t) for t in TEXTS]) == _plain([b.analyze(t) for t in TEXTS])
    engine = a._engine
    a.close()
    b.close()
    assert engine is not None
    assert engine._keepalive == ()  # type: ignore[attr-defined]
    raw.unlink()  # the mapping is closed (Windows refuses to delete a mapped file)
