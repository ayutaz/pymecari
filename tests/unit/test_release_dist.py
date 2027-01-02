"""Offline release gates, including CRLF checkouts and compressed Linux tags."""

import io
import os
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest
from scripts import build_native
from scripts.ci import check_dist

META = b"""Metadata-Version: 2.4
Name: pymecari
Version: 0.5.0
License-Expression: Apache-2.0
Summary: fixture
Requires-Python: >=3.11

[Docs](https://example.org/)
"""


def test_release_requires_all_six_wheels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with tarfile.open(tmp_path / "pymecari-0.5.0.tar.gz", "w:gz") as tar:
        item = tarfile.TarInfo("pymecari-0.5.0/PKG-INFO")
        item.size = len(META)
        tar.addfile(item, io.BytesIO(META))
    for tag in (
        "manylinux_2_27_x86_64.manylinux_2_28_x86_64",
        "manylinux_2_28_aarch64",
        "macosx_11_0_arm64",
        "macosx_11_0_x86_64",
        "win_amd64",
        "win_arm64",
    ):
        wheel = tmp_path / f"pymecari-0.5.0-py3-none-{tag}.whl"
        with zipfile.ZipFile(wheel, "w") as z:
            z.writestr("pymecari-0.5.0.dist-info/METADATA", META)
            z.writestr("pymecari-0.5.0.dist-info/WHEEL", "Root-Is-Purelib: false\n")
    monkeypatch.setattr("sys.argv", ["check_dist", str(tmp_path), "--tag", "v0.5.0"])
    assert check_dist.main() == 0
    wheel.unlink()
    assert check_dist.main() == 1
    assert "missing archive for windows-arm64" in capsys.readouterr().out
    mixed = next(tmp_path.glob("*win_amd64.whl"))
    mixed.rename(mixed.with_suffix(".win_arm64.whl"))
    assert check_dist.main() == 1
    assert "mixed wheel tags" in capsys.readouterr().out


@pytest.mark.skipif(not shutil.which("git"), reason="requires git archive")
def test_sdist_uses_pinned_bytes_without_editing_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream = tmp_path / "upstream"
    upstream.mkdir()

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "-c", "core.autocrlf=true", *args], cwd=upstream, text=True
        ).strip()

    git("init", "-q")
    source = upstream / "MODULE.bazel"
    source.write_bytes(b"module()\r\n")
    git("add", "MODULE.bazel")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@localhost",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    pin = tmp_path / "pin"
    pin.write_text(git("rev-parse", "HEAD"), encoding="ascii")
    monkeypatch.setattr(build_native, "UPSTREAM_DIR", upstream)
    monkeypatch.setattr(build_native, "UPSTREAM_COMMIT_FILE", pin)
    monkeypatch.delenv("PYMECARI_NO_GIT", raising=False)
    release = tmp_path / "release"
    member = release / "third_party/mecari/MODULE.bazel"
    member.parent.mkdir(parents=True)
    os.link(source, member)
    build_native.prepare_sdist_upstream(release)
    assert source.read_bytes() == b"module()\r\n"
    assert member.read_bytes() == b"module()\n"


@pytest.mark.parametrize("link", ["[docs](docs/API.md)", "[ja]: README_ja.md", "[ex](/examples/)"])
def test_relative_project_links_are_rejected(link: str) -> None:
    errors: list[str] = []
    check_dist.description(META.decode() + link, "fixture", errors)
    assert len(errors) == 1
    assert "relative project link" in errors[0]


def test_readme_links_match_in_both_languages() -> None:
    import re

    links = []
    for filename in ("README.md", "README_ja.md"):
        readme = (Path(__file__).parents[2] / filename).read_text(encoding="utf-8")
        errors: list[str] = []
        check_dist.description("\n" + readme, filename, errors)
        assert not errors
        pages = "https://ayutaz.github.io/pymecari/"
        targets = re.findall(r"\]\(([^)]+)\)", readme)
        local = [target for target in targets if target.startswith(pages)]
        assert local
        for target in local:
            assert target.startswith(pages + "ja/") == (filename == "README_ja.md")
        # Compare the complete path, anchor and multiplicity after checking the locale.
        links.append(sorted(target.replace(pages + "ja/", pages, 1) for target in targets))
    assert links[0] == links[1]


def test_description_normalizes_windows_metadata() -> None:
    errors: list[str] = []
    text = META.decode() + "Another line.\n"
    assert check_dist.description(text, "linux", errors) == check_dist.description(
        text.replace("\n", "\r\n"), "windows", errors
    )
    assert not errors
