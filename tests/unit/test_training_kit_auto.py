"""Acquisition and extraction checks for the optional training kit."""

import hashlib
import io
import tarfile

import pytest

from pymecari import training_kit


def _archive(path, name: str) -> str:
    with tarfile.open(path, "w:gz") as bundle:
        member = tarfile.TarInfo(training_kit._PREFIX + name)
        member.mode = 0o644
        member.size = 1
        bundle.addfile(member, io.BytesIO(b"x"))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_name(training_kit.TRAINING_KIT_CHECKSUM).write_text(
        f"{digest}  {training_kit.TRAINING_KIT_ARCHIVE}\n", encoding="ascii"
    )
    return digest


def test_platform_gate_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(training_kit.platform, "system", lambda: "Windows")
    assert not training_kit.is_supported_platform()
    with pytest.raises(training_kit.TrainingKitUnsupportedPlatform):
        training_kit.download_training_kit(destination=tmp_path, offline=True)


@pytest.mark.parametrize("release", ["main", "v0.6.0-rc1", "../v0.6.0"])
def test_release_and_url_overrides_are_bounded(release):
    with pytest.raises(training_kit.TrainingKitError):
        training_kit.training_kit_url(release=release)
    with pytest.raises(training_kit.TrainingKitError):
        training_kit.training_kit_url(url="file:///tmp/training-kit.tar.gz")


def test_install_rejects_traversal_and_unexpected_members(tmp_path):
    archive = tmp_path / training_kit.TRAINING_KIT_ARCHIVE
    digest = _archive(archive, "../outside")
    with pytest.raises(training_kit.TrainingKitIntegrityError):
        training_kit.install_training_kit(archive, expected_sha256=digest, require_supported=False)
    assert not (tmp_path / "outside").exists()


def test_checksum_sidecar_is_checked(tmp_path):
    archive = tmp_path / training_kit.TRAINING_KIT_ARCHIVE
    digest = _archive(archive, "unexpected")
    with pytest.raises(training_kit.TrainingKitIntegrityError):
        training_kit.install_training_kit(
            archive, expected_sha256="0" * 64, require_supported=False
        )
    assert digest != "0" * 64
