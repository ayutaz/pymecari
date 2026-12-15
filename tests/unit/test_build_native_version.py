"""scripts/build_native.py: the version compiled into mecari_build_info.

``package_version()`` must give a real version outside the wheel build too
(``python scripts/build_native.py`` without ``src/pymecari/_version.py``), and
fall back to ``0.0.0+unknown`` without breaking in an unpacked sdist without
git. No native library, Bazel or network is needed.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_native.py"


@pytest.fixture(scope="module")
def bn() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("pymecari_build_native_under_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYMECARI_NATIVE_VERSION", raising=False)
    monkeypatch.delenv("PYMECARI_NO_GIT", raising=False)


@pytest.fixture
def no_scm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``import setuptools_scm`` fail."""
    monkeypatch.setitem(sys.modules, "setuptools_scm", None)


def _fake_scm(monkeypatch: pytest.MonkeyPatch, get_version) -> None:
    mod = types.ModuleType("setuptools_scm")
    mod.get_version = get_version  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "setuptools_scm", mod)


GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        [
            GIT,
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
    )
    return res.stdout.decode().strip()


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "pymecari"
    r.mkdir()
    _git(r, "init", "-q")
    _commit(r, "a")
    return r


# --------------------------------------------------------------- describe parsing


@pytest.mark.parametrize(
    ("describe", "count", "expected"),
    [
        ("v0.1.0-0-gabc1234", None, "0.1.0"),
        ("0.2.0-0-gabc1234", None, "0.2.0"),
        ("v0.1.0-3-gabc1234", None, "0.1.1.dev3+gabc1234"),
        ("v0.1.0-0-gabc1234-dirty", None, "0.1.1.dev0+gabc1234.dirty"),
        ("v0.1.0-3-gabc1234-dirty", None, "0.1.1.dev3+gabc1234.dirty"),
        ("v1.2-5-gdeadbeef", None, "1.3.dev5+gdeadbeef"),
        ("v0.1.0rc1-0-gabc1234", None, "0.1.0rc1"),
        ("v0.1.0rc1-2-gabc1234", None, "0.1.0rc2.dev2+gabc1234"),
        ("abc1234", 28, "0.1.dev28+gabc1234"),
        ("abc1234-dirty", 28, "0.1.dev28+gabc1234.dirty"),
        ("abc1234", None, None),
        ("release-foo-2-gabc1234", None, None),
        ("", None, None),
    ],
)
def test_version_from_git_describe(bn, describe, count, expected) -> None:
    assert bn.version_from_git_describe(describe, count) == expected


# --------------------------------------------------------------- precedence


def test_env_overrides_everything(bn, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYMECARI_NATIVE_VERSION", "9.9.9")
    assert bn.package_version(tmp_path) == "9.9.9"


@pytest.mark.parametrize(
    "text",
    [
        "__version__ = version = '0.3.0'\n",
        '__version__ = "0.3.0"\n',
    ],
)
def test_version_file_first(bn, monkeypatch, tmp_path, text) -> None:
    vf = tmp_path / "src" / "pymecari" / "_version.py"
    vf.parent.mkdir(parents=True)
    vf.write_text(text, encoding="utf-8")
    _fake_scm(monkeypatch, lambda **_: pytest.fail("setuptools_scm must not be asked"))
    assert bn.package_version(tmp_path) == "0.3.0"


def test_setuptools_scm_used_without_version_file(bn, monkeypatch, tmp_path) -> None:
    seen = {}

    def get_version(**kw):
        seen.update(kw)
        return "0.4.0.dev1+gabc"

    _fake_scm(monkeypatch, get_version)
    assert bn.package_version(tmp_path) == "0.4.0.dev1+gabc"
    assert Path(seen["root"]) == tmp_path


def test_setuptools_scm_failure_falls_through(bn, monkeypatch, tmp_path) -> None:
    def get_version(**_):
        raise LookupError("no version")

    _fake_scm(monkeypatch, get_version)
    (tmp_path / "PKG-INFO").write_text(
        "Metadata-Version: 2.4\nName: pymecari\nVersion: 0.5.0\n", encoding="utf-8"
    )
    assert bn.package_version(tmp_path) == "0.5.0"


@pytest.mark.usefixtures("no_scm")
def test_sdist_without_git_uses_pkg_info(bn, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYMECARI_NO_GIT", "1")
    (tmp_path / "PKG-INFO").write_text(
        "Metadata-Version: 2.4\nName: pymecari\nVersion: 0.1.0\n", encoding="utf-8"
    )
    assert bn.package_version(tmp_path) == "0.1.0"


@pytest.mark.usefixtures("no_scm")
def test_unknown_without_any_source(bn, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYMECARI_NO_GIT", "1")
    assert bn.package_version(tmp_path) == bn.UNKNOWN_VERSION == "0.0.0+unknown"


@pytest.mark.usefixtures("no_scm")
def test_upstream_commit_file_is_not_a_version(bn, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYMECARI_NO_GIT", "1")
    (tmp_path / "native").mkdir()
    (tmp_path / "native" / "UPSTREAM_COMMIT").write_text(
        "8c688b865ea15adec1c7d8a7454d5dee6aa8ea95\n", encoding="utf-8"
    )
    assert bn.package_version(tmp_path) == "0.0.0+unknown"


# --------------------------------------------------------------- git describe (real git)


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_git_tag_exact(bn, repo) -> None:
    _git(repo, "tag", "v0.1.0")
    assert bn.package_version(repo) == "0.1.0"


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_git_after_tag_and_dirty(bn, repo) -> None:
    _git(repo, "tag", "v0.1.0")
    _commit(repo, "b")
    _commit(repo, "c")
    node = _git(repo, "rev-parse", "--short", "HEAD")
    v = bn.package_version(repo)
    assert v.startswith("0.1.1.dev2+g")
    assert node.startswith(v.split("+g", 1)[1]) or v.split("+g", 1)[1].startswith(node)
    (repo / "c").write_text("changed", encoding="utf-8")
    assert bn.package_version(repo).endswith(".dirty")


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_git_ignores_non_version_tags(bn, repo) -> None:
    _git(repo, "tag", "v0.1.0")
    _commit(repo, "b")
    _git(repo, "tag", "probe-platforms")
    assert bn.package_version(repo).startswith("0.1.1.dev1+g")


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_git_without_tags(bn, repo) -> None:
    _commit(repo, "b")
    v = bn.package_version(repo)
    assert v.startswith("0.1.dev2+g"), v


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_enclosing_repository_is_ignored(bn, repo) -> None:
    """An sdist unpacked inside another checkout must not take its version."""
    _git(repo, "tag", "v7.0.0")
    sdist = repo / "dist" / "pymecari-0.1.0"
    sdist.mkdir(parents=True)
    assert bn.package_version(sdist) == "0.0.0+unknown"
    (sdist / "PKG-INFO").write_text("Version: 0.1.0\n", encoding="utf-8")
    assert bn.package_version(sdist) == "0.1.0"


@needs_git
@pytest.mark.usefixtures("no_scm")
def test_no_git_env_skips_git(bn, monkeypatch, repo) -> None:
    _git(repo, "tag", "v0.1.0")
    monkeypatch.setenv("PYMECARI_NO_GIT", "1")
    assert bn.package_version(repo) == "0.0.0+unknown"


@needs_git
def test_real_setuptools_scm_ignores_enclosing_repository(bn, repo) -> None:
    pytest.importorskip("setuptools_scm")
    _git(repo, "tag", "v7.0.0")
    sdist = repo / "dist" / "pymecari-0.1.0"
    sdist.mkdir(parents=True)
    assert bn.package_version(sdist) == "0.0.0+unknown"
    assert bn.package_version(repo) == "7.0.0"
