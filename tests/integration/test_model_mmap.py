"""Memory-mapped loading of the uncompressed model (ABI v1 minor >= 2)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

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
def test_mmap_equals_xz(private_cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pymecari import Analyzer

    monkeypatch.setenv("PYMECARI_MMAP", "0")
    with Analyzer("prons") as a:
        assert a.model_info.path is not None
        assert a.model_info.path.endswith(".bin.xz")
        want = [a.analyze(t) for t in TEXTS]
    assert not (private_cache / "mecari_prons.bin").exists()

    monkeypatch.delenv("PYMECARI_MMAP")
    with Analyzer("prons") as a:  # creates the .bin, then maps it
        assert a.model_info.path == str(private_cache / "mecari_prons.bin")
        assert _plain([a.analyze(t) for t in TEXTS]) == _plain(want)
        assert _plain(a.analyze_batch(TEXTS, num_threads=3)) == _plain(want)
    assert (private_cache / "mecari_prons.bin").stat().st_size == 17444288
    with Analyzer("prons") as a:  # reuses it
        assert _plain([a.analyze(t) for t in TEXTS]) == _plain(want)


@pytest.mark.usefixtures("needs_no_copy")
def test_corrupted_bin_falls_back_and_is_removed(private_cache: Path) -> None:
    from pymecari import Analyzer

    bad = private_cache / "mecari_prons.bin"
    bad.write_bytes(b"\0" * 17444288)  # right size, wrong content
    with Analyzer("prons") as a:
        assert a.model_info.path is not None
        assert a.model_info.path.endswith(".bin.xz")
        assert a.reading("今日はいい天気です。") == "きょーわいーてんきです"
    assert not bad.exists()


@pytest.mark.usefixtures("needs_no_copy")
def test_offline_with_only_the_bin(private_cache: Path) -> None:
    from pymecari import Analyzer

    with Analyzer("prons", offline=True):
        pass
    (private_cache / "mecari_prons.bin.xz").unlink()
    with Analyzer("prons", offline=True) as a:
        assert a.reading("今日はいい天気です。") == "きょーわいーてんきです"


@pytest.mark.usefixtures("needs_no_copy")
def test_model_path_raw_bin_is_mapped(private_cache: Path, tmp_path: Path) -> None:
    from pymecari import Analyzer, models

    path = models.ensure_model_bin("prons", offline=True)
    assert path is not None
    raw = tmp_path / "custom.bin"
    shutil.copy2(path, raw)
    a = Analyzer(model_path=raw)
    b = Analyzer(model_path=private_cache / "mecari_prons.bin.xz")
    assert _plain([a.analyze(t) for t in TEXTS]) == _plain([b.analyze(t) for t in TEXTS])
    engine = a._engine
    a.close()
    b.close()
    assert engine is not None
    assert engine._keepalive == ()  # type: ignore[attr-defined]
    raw.unlink()  # the mapping is closed (Windows refuses to delete a mapped file)
