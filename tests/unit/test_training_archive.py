"""The kit has a separate Linux runtime contract from the inference wheel."""

import hashlib
import io
import tarfile
from pathlib import Path

import pytest
from scripts.ci import check_training_archive as kit

READELF = """
 [Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]
 (NEEDED) Shared library: [libc.so.6]
 Name: GLIBC_2.9
 Name: GLIBC_2.27
 Name: GLIBCXX_3.4.21
 Name: CXXABI_1.3.11
"""


def test_runtime_uses_numeric_versions_and_rejects_drift() -> None:
    assert kit.runtime(READELF)["required_symbols"]["GLIBC"] == "2.27"
    with pytest.raises(ValueError, match="increased"):
        kit.runtime(READELF + "Name: GLIBC_2.38")
    with pytest.raises(ValueError, match="imports"):
        kit.runtime(READELF.replace("libc.so.6", "libextra.so"))
    with pytest.raises(ValueError, match="missing"):
        kit.runtime(READELF.replace("GLIBCXX_", "OTHER_"))


@pytest.mark.parametrize(
    ("name", "error"),
    [("LICENSE", "notice mismatch"), ("extra.bin", "unexpected"), ("../file", "unexpected")],
)
def test_archive_checks_bytes_and_members(tmp_path: Path, name: str, error: str) -> None:
    archive = tmp_path / kit.ARCHIVE
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo(kit.PREFIX + name)
        member.size = 1
        tar.addfile(member, io.BytesIO(b"x"))
    checksum = tmp_path / (kit.ARCHIVE + ".sha256")
    checksum.write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        kit.verify(archive, tmp_path / "kit")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum.write_bytes(f"{digest}  {kit.ARCHIVE}\n".encode())
    with pytest.raises(ValueError, match=error):
        kit.verify(archive, tmp_path / "kit")


def test_arm_distinct_runtime():
    arm = READELF.replace("/lib64/ld-linux-x86-64.so.2", "/lib/ld-linux-aarch64.so.1").replace(
        "2.27", "2.38"
    )
    assert kit.runtime(arm, arm=True)["required_symbols"]["GLIBC"] == "2.38"
    with pytest.raises(ValueError, match="interpreter"):
        kit.runtime(arm)
    with pytest.raises(ValueError, match="increased"):
        kit.runtime(arm + "Name: GLIBC_2.39", arm=True)


def test_other_architecture_uses_its_own_checksum(tmp_path: Path) -> None:
    archive = tmp_path / (kit.ARM if kit.ARCHIVE != kit.ARM else kit.X86)
    archive.write_bytes(b"wrong")
    archive.with_name(archive.name + ".sha256").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="checksum mismatch"):
        kit.verify(archive, tmp_path / "extracted")
