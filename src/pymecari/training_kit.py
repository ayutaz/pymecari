"""Download, verify and install the optional pronunciation-training kit.

The kit is a separate Linux archive for x86_64 or aarch64.  Importing this module never makes
a network request.  Call :func:`ensure_training_kit` explicitly, or pass
``--auto-tools`` to the training command, to opt in to a download.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .models import cache_dir

TRAINING_KIT_RELEASE = "v0.7.0"
_ARM = platform.system() == "Linux" and platform.machine().lower() in {"aarch64", "arm64"}
_ARCH = "aarch64" if _ARM else "x86_64"
TRAINING_KIT_ARCHIVE = f"pymecari-training-linux-{_ARCH}.tar.gz"
TRAINING_KIT_CHECKSUM = TRAINING_KIT_ARCHIVE + ".sha256"
TRAINING_KIT_FORMAT = "pymecari-training-kit-v1"
TRAINING_KIT_UPSTREAM = "4c44452e73ad097f327999efd3e6e4d7a26811dd"
TRAINING_KIT_ICU_SHA256 = "2800bb8bade5c348481133a99b1b23dde77835d91f769a9e0b584b3c3a0dc259"
TRAINING_KIT_SIZE = 3_864_743 if _ARM else 3_829_706
TRAINING_KIT_SHA256 = (
    "6bcbd78d06d498d64035283673699c287fa2877b3be25e6b341858997ada2eec"
    if _ARM
    else "620774b2ba9c9947aae51eaacd3ea7a9e35800410d36f038e9dbb9aa050012bb"
)
TRAINING_KIT_URL = (
    "https://github.com/ayutaz/pymecari/releases/download/"
    f"{TRAINING_KIT_RELEASE}/{TRAINING_KIT_ARCHIVE}"
)
_PREFIX = "pymecari-training/"
_TOOLS = ("mecari_train_main", "quantize_model_main")
_TOOL_KEYS = {
    "mecari_train_main": "mecari_train_main",
    "quantize_model_main": "tools/quantize_model_main",
}
_ICU = "runfiles/_main/mecari/bazel/icudt78l.dat"
_LICENSE_NAMES = frozenset(
    {
        "abseil-cpp-LICENSE",
        "flatbuffers-LICENSE",
        "gloop-LICENSE",
        "googleapis-LICENSE",
        "icu-LICENSE",
        "libunibreak-LICENCE",
        "marisa-trie-COPYING.md",
        "mecari-LICENSE",
        "protobuf-LICENSE",
        "re2-LICENSE",
        "rules_cc-LICENSE",
        "subako_nlp-LICENSE",
        "tcmalloc-LICENSE",
        "tenji-LICENSE",
        "xxhash-LICENSE",
        "xz-COPYING",
        "zlib-LICENSE",
    }
)
_MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
_CHECKSUM_FIELDS = 2
_SHA256_HEX_LENGTH = 64


class TrainingKitError(RuntimeError):
    """Base error for training-kit acquisition and validation."""


class TrainingKitUnsupportedPlatform(TrainingKitError):
    """The optional training kit is unavailable on this operating system."""


class TrainingKitIntegrityError(TrainingKitError):
    """The archive, manifest or extracted files failed verification."""


class TrainingKitUnavailable(TrainingKitError):
    """The kit is required offline but is not present in the cache."""


@dataclass(frozen=True)
class TrainingKitPaths:
    """Paths to a verified archive and its extracted kit directory."""

    archive: Path
    root: Path
    sha256: str


def is_supported_platform() -> bool:
    """Return whether the supplied kit can execute on this host."""

    return platform.system() == "Linux" and platform.machine().lower() in {
        "x86_64",
        "amd64",
        "aarch64",
        "arm64",
    }


def _require_supported() -> None:
    if not is_supported_platform():
        raise TrainingKitUnsupportedPlatform(
            "the pronunciation training kit supports Linux x86_64 or aarch64 only"
        )


def _offline(value: bool | None) -> bool:
    return bool(value) or os.environ.get("PYMECARI_OFFLINE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _release(value: str | None) -> str:
    selected = value or os.environ.get("PYMECARI_TRAINING_KIT_RELEASE") or TRAINING_KIT_RELEASE
    normalized = selected if selected.startswith("v") else "v" + selected
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", normalized):
        raise TrainingKitError("training kit release must be a fixed vX.Y.Z version")
    return normalized


def training_kit_url(*, release: str | None = None, url: str | None = None) -> str:
    """Return the archive URL, honoring an explicit test or mirror override."""

    selected = url or os.environ.get("PYMECARI_TRAINING_KIT_URL")
    if selected:
        parsed = urlparse(selected)
        if parsed.scheme != "https" or not parsed.netloc:
            raise TrainingKitError("training kit URL must be an explicit HTTPS archive URL")
        return selected
    return (
        "https://github.com/ayutaz/pymecari/releases/download/"
        f"{_release(release)}/{TRAINING_KIT_ARCHIVE}"
    )


def _cache_root(release: str) -> Path:
    override = os.environ.get("PYMECARI_TRAINING_KIT_CACHE_DIR")
    return Path(override).expanduser() if override else cache_dir() / "training-kits" / release


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values: dict[str, object] = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"duplicate training kit manifest key: {key}")
        values[key] = value
    return values


def _read_checksum(path: Path, *, archive_name: str = TRAINING_KIT_ARCHIVE) -> str:
    try:
        fields = path.read_text(encoding="ascii").strip().split()
    except (OSError, UnicodeError) as exc:
        raise TrainingKitIntegrityError(f"cannot read training kit checksum: {path}") from exc
    if (
        len(fields) != _CHECKSUM_FIELDS
        or fields[1].lstrip("*") != archive_name
        or len(fields[0]) != _SHA256_HEX_LENGTH
    ):
        raise TrainingKitIntegrityError("invalid training kit checksum sidecar")
    try:
        int(fields[0], 16)
    except ValueError as exc:
        raise TrainingKitIntegrityError("invalid training kit checksum sidecar") from exc
    return fields[0].lower()


def _verify_archive(archive: Path, expected_sha256: str | None = None) -> str:
    if archive.name != TRAINING_KIT_ARCHIVE:
        raise TrainingKitIntegrityError(f"unexpected training kit archive name: {archive.name}")
    if not archive.is_file() or archive.stat().st_size > _MAX_ARCHIVE_BYTES:
        raise TrainingKitIntegrityError("training kit archive is missing or too large")
    if expected_sha256 is None and archive.stat().st_size != TRAINING_KIT_SIZE:
        raise TrainingKitIntegrityError("unexpected training kit archive size")
    digest = _digest(archive)
    sidecar = archive.with_name(TRAINING_KIT_CHECKSUM)
    sidecar_digest = _read_checksum(sidecar) if sidecar.exists() else None
    expected = expected_sha256 or TRAINING_KIT_SHA256
    if sidecar_digest is None:
        raise TrainingKitIntegrityError("training kit checksum sidecar is missing")
    if sidecar_digest != TRAINING_KIT_SHA256 and expected_sha256 is None:
        raise TrainingKitIntegrityError(
            f"training kit checksum sidecar is not pinned for {TRAINING_KIT_RELEASE}"
        )
    if sidecar_digest is not None and sidecar_digest != expected.lower():
        raise TrainingKitIntegrityError(
            "training kit checksum sidecar disagrees with the expected digest"
        )
    if digest != expected.lower():
        raise TrainingKitIntegrityError(
            f"training kit checksum mismatch: expected {expected.lower()}, got {digest}"
        )
    return digest


def _expected_members() -> set[str]:
    return {
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "tools.json",
        _ICU,
        *(f"bin/{name}" for name in _TOOLS),
        *(f"licenses/{name}" for name in _LICENSE_NAMES),
        "licenses/mecari-LICENSE",
    }


def _validate_manifest(root: Path) -> None:
    try:
        manifest = json.loads((root / "tools.json").read_bytes(), object_pairs_hook=_unique_pairs)
    except (OSError, ValueError, UnicodeError) as exc:
        raise TrainingKitIntegrityError("invalid training kit tools.json") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != TRAINING_KIT_FORMAT:
        raise TrainingKitIntegrityError("unexpected training kit format")
    if manifest.get("upstream") != TRAINING_KIT_UPSTREAM:
        raise TrainingKitIntegrityError("unexpected training kit Mecari revision")
    try:
        icu_digest = _digest(root / _ICU)
    except OSError as exc:
        raise TrainingKitIntegrityError("training kit ICU data is missing") from exc
    if (
        manifest.get("icu_sha256") != TRAINING_KIT_ICU_SHA256
        or icu_digest != TRAINING_KIT_ICU_SHA256
    ):
        raise TrainingKitIntegrityError("unexpected training kit ICU data")
    inputs = manifest.get("inputs")
    if not isinstance(inputs, dict):
        raise TrainingKitIntegrityError("training kit tool manifest is missing inputs")
    for name in _TOOLS:
        path = root / "bin" / name
        key = _TOOL_KEYS[name]
        item = inputs.get(key)
        try:
            actual = _digest(path)
        except OSError as exc:
            raise TrainingKitIntegrityError(f"training kit tool is missing: {name}") from exc
        if not path.is_file() or not isinstance(item, dict) or item.get("sha256") != actual:
            raise TrainingKitIntegrityError(f"training kit tool verification failed: {name}")
        if not os.access(path, os.X_OK):
            raise TrainingKitIntegrityError(f"training kit tool is not executable: {name}")


def _compare_files(archive: Path, root: Path) -> None:
    """Match even a reused installation to the checked archive."""
    expected = _expected_members()
    files = set()
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise TrainingKitIntegrityError("unexpected file in cached training kit")
        if path.is_file():
            files.add(path.relative_to(root).as_posix())
    if files != expected:
        raise TrainingKitIntegrityError("cached training kit has an unexpected file list")
    with tarfile.open(archive, "r:gz") as bundle:
        for item in bundle:
            name = item.name.removeprefix(_PREFIX)
            if name not in expected or not item.isfile() or not item.name.startswith(_PREFIX):
                raise TrainingKitIntegrityError("unexpected training archive member")
            stream = bundle.extractfile(item)
            if (
                stream is None
                or item.size > _MAX_ARCHIVE_BYTES
                or _digest(root / name) != hashlib.sha256(stream.read()).hexdigest()
            ):
                raise TrainingKitIntegrityError("cached training kit differs from its archive")
            expected.remove(name)
        if expected:
            raise TrainingKitIntegrityError("incomplete training kit")


def _extract(archive: Path, destination: Path) -> Path:
    parent = destination.parent
    parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise TrainingKitIntegrityError("training kit directory must not be a symlink")
    if destination.exists():
        if destination.is_dir():
            try:
                _validate_manifest(destination)
                _compare_files(archive, destination)
                return destination
            except TrainingKitError:
                raise TrainingKitIntegrityError(
                    f"destination already exists and is not a valid kit: {destination}"
                ) from None
        raise TrainingKitIntegrityError(
            f"training kit destination is not a directory: {destination}"
        )
    temporary = Path(tempfile.mkdtemp(prefix=".pymecari-training-", dir=parent))
    try:
        expected = _expected_members()
        seen: set[str] = set()
        remaining = _MAX_ARCHIVE_BYTES
        with tarfile.open(archive, "r:gz") as bundle:
            for member in bundle:
                if not member.name.startswith(_PREFIX):
                    raise TrainingKitIntegrityError("training kit member has an unsafe prefix")
                name = member.name.removeprefix(_PREFIX)
                if name not in expected or name in seen or not member.isfile():
                    raise TrainingKitIntegrityError(
                        f"unexpected training kit member: {member.name}"
                    )
                if member.mode != (0o755 if name.startswith("bin/") else 0o644):
                    raise TrainingKitIntegrityError(f"unexpected training kit mode: {member.name}")
                stream = bundle.extractfile(member)
                if stream is None:
                    raise TrainingKitIntegrityError(
                        f"cannot read training kit member: {member.name}"
                    )
                target = temporary / name
                target.parent.mkdir(parents=True, exist_ok=True)
                remaining -= member.size
                if remaining < 0 or member.size < 0:
                    raise TrainingKitIntegrityError("expanded training kit exceeds size limit")
                target.write_bytes(stream.read())
                target.chmod(member.mode)
                seen.add(name)
        if seen != expected:
            raise TrainingKitIntegrityError("training kit is incomplete")
        _validate_manifest(temporary)
        os.replace(temporary, destination)
        return destination
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def install_training_kit(
    archive: str | os.PathLike[str],
    *,
    destination: str | os.PathLike[str] | None = None,
    expected_sha256: str | None = None,
    require_supported: bool = True,
) -> Path:
    """Verify and safely extract an archive, returning its kit root."""

    if require_supported:
        _require_supported()
    path = Path(archive).expanduser().resolve(strict=True)
    _verify_archive(path, expected_sha256)
    target = Path(destination).expanduser() if destination else path.parent / "pymecari-training"
    try:
        return _extract(path, target.absolute())
    except (tarfile.TarError, EOFError) as exc:
        raise TrainingKitIntegrityError("invalid training kit archive") from exc


def download_training_kit(
    *,
    destination: str | os.PathLike[str] | None = None,
    release: str | None = None,
    url: str | None = None,
    expected_sha256: str | None = None,
    offline: bool | None = None,
) -> Path:
    """Download and checksum a kit archive, returning its local archive path."""

    _require_supported()
    rel = _release(release)
    root = Path(destination).expanduser() if destination else _cache_root(rel)
    root.mkdir(parents=True, exist_ok=True)
    archive = root / TRAINING_KIT_ARCHIVE
    sidecar = root / TRAINING_KIT_CHECKSUM
    if archive.exists() and sidecar.exists():
        _verify_archive(archive, expected_sha256)
        return archive
    if _offline(offline):
        raise TrainingKitUnavailable("training kit is not cached and offline mode is enabled")
    base_url = training_kit_url(release=rel, url=url)
    checksum_url = base_url + ".sha256"
    temporary = Path(tempfile.mkdtemp(prefix=".pymecari-download-", dir=root))
    try:
        for remote, target in (
            (checksum_url, temporary / TRAINING_KIT_CHECKSUM),
            (base_url, temporary / TRAINING_KIT_ARCHIVE),
        ):
            request = urllib.request.Request(remote, headers={"User-Agent": "pymecari"})
            try:
                with (
                    urllib.request.urlopen(request, timeout=60) as response,
                    target.open("xb") as output,
                ):
                    size = 0
                    while chunk := response.read(1024 * 1024):
                        size += len(chunk)
                        if size > _MAX_ARCHIVE_BYTES:
                            raise TrainingKitIntegrityError("training kit download is too large")
                        output.write(chunk)
            except Exception as exc:
                if isinstance(exc, TrainingKitError):
                    raise
                raise TrainingKitUnavailable("cannot download training kit") from exc
        _verify_archive(temporary / TRAINING_KIT_ARCHIVE, expected_sha256)
        os.replace(temporary / TRAINING_KIT_CHECKSUM, sidecar)
        os.replace(temporary / TRAINING_KIT_ARCHIVE, archive)
        return archive
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def ensure_training_kit(
    *,
    destination: str | os.PathLike[str] | None = None,
    release: str | None = None,
    url: str | None = None,
    expected_sha256: str | None = None,
    offline: bool | None = None,
) -> Path:
    """Return a verified extracted kit, downloading it when permitted."""

    _require_supported()
    rel = _release(release)
    root = Path(destination).expanduser() if destination else _cache_root(rel)
    kit_root = root / "pymecari-training"
    archive = download_training_kit(
        destination=root,
        release=rel,
        url=url,
        expected_sha256=expected_sha256,
        offline=offline,
    )
    return install_training_kit(archive, destination=kit_root, expected_sha256=expected_sha256)


__all__ = [
    "TRAINING_KIT_ARCHIVE",
    "TRAINING_KIT_CHECKSUM",
    "TRAINING_KIT_FORMAT",
    "TRAINING_KIT_RELEASE",
    "TRAINING_KIT_SHA256",
    "TRAINING_KIT_SIZE",
    "TRAINING_KIT_URL",
    "TrainingKitError",
    "TrainingKitIntegrityError",
    "TrainingKitPaths",
    "TrainingKitUnavailable",
    "TrainingKitUnsupportedPlatform",
    "download_training_kit",
    "ensure_training_kit",
    "install_training_kit",
    "is_supported_platform",
    "training_kit_url",
]
