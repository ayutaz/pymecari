from __future__ import annotations

import io
import json
import tarfile
import zipfile
from pathlib import Path

from scripts.audit_artifacts import inspect_artifact, main


def _wheel(path: Path, *, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)


def _sdist(path: Path, *, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


def _valid_wheel(path: Path) -> None:
    _wheel(
        path,
        members={
            "pymecari/__init__.py": "__version__ = '0.5.0'\n",
            "pymecari-0.5.0.dist-info/METADATA": (
                "Name: pymecari\nVersion: 0.5.0\nLicense: Apache-2.0\n"
            ),
            "pymecari-0.5.0.dist-info/WHEEL": "Wheel-Version: 1.0\nTag: py3-none-any\n",
            "pymecari-0.5.0.dist-info/LICENSE": "Apache License\n",
        },
    )


def test_wheel_inventory_and_metadata(tmp_path: Path) -> None:
    wheel = tmp_path / "pymecari-0.5.0-py3-none-any.whl"
    _valid_wheel(wheel)

    report = inspect_artifact(wheel)

    assert report.ok
    assert report.kind == "wheel"
    assert report.metadata["version"] == "0.5.0"
    assert report.tags == ("py3-none-any",)
    assert report.sha256
    assert report.size > 0
    assert report.total_member_bytes > 0


def test_forbidden_model_and_private_member_are_reported(tmp_path: Path) -> None:
    wheel = tmp_path / "bad.whl"
    _wheel(
        wheel, members={"pymecari/mecari_readings.bin": "model", "../../Users/yuta/x": "private"}
    )

    report = inspect_artifact(wheel)

    assert not report.ok
    assert any("model binary" in item for item in report.forbidden)
    assert any("unsafe member path" in item for item in report.forbidden)


def test_sdist_is_inventoried_without_extraction_and_native_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "pymecari-0.5.0.tar.gz"
    _sdist(
        archive,
        members={
            "pymecari-0.5.0/PKG-INFO": b"Name: pymecari\nVersion: 0.5.0\n",
            "pymecari-0.5.0/src/pymecari/__init__.py": b"",
            "pymecari-0.5.0/native/BUILD": b"cc_library(name = 'native')",
            "pymecari-0.5.0/src/pymecari/_lib/": b"",
            "pymecari-0.5.0/src/pymecari/_lib/libmecari.so": b"binary",
        },
    )

    report = inspect_artifact(archive)

    assert report.metadata["name"] == "pymecari"
    assert any("prebuilt native" in item for item in report.forbidden)
    assert not (tmp_path / "pymecari-0.5.0").is_dir()


def test_cli_json_output_and_directory_selection(tmp_path: Path, monkeypatch, capsys) -> None:
    wheel = tmp_path / "pymecari-0.5.0-py3-none-any.whl"
    _valid_wheel(wheel)
    output = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["audit_artifacts", str(tmp_path), "--output", str(output)])

    assert main() == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["artifacts"][0]["name"] == wheel.name
    assert capsys.readouterr().out == ""
