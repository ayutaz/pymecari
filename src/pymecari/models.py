"""Model definitions, download, integrity verification and caching.

Nothing in this module touches the network at import time. Models are fetched
lazily by :func:`ensure_model` (used by the analyzer) or explicitly with
:func:`download_model`.

Cache layout::

    <cache_dir()>/models/<release>/<filename>                  the model
    <cache_dir()>/models/<release>/<filename>.verified         verification marker (JSON)
    <cache_dir()>/models/<release>/<filename>.lock             inter-process download lock
    <cache_dir()>/models/<release>/mecari_<name>.bin           uncompressed (ensure_model_bin)

Models with a non-``None`` ``cache_namespace`` use
``models/<cache_namespace>/<release>/``.  The namespace is omitted for the
historical Mecari cache layout.

Environment variables (read on every call, never cached):

``PYMECARI_CACHE_DIR``
    Cache root. Takes precedence over everything else.
``XDG_CACHE_HOME``
    When set (absolute path), the cache root is ``$XDG_CACHE_HOME/pymecari``.
``PYMECARI_OFFLINE``
    ``1``/``true``/``yes``/``on`` forbids downloads.
``PYMECARI_MODEL_BASE_URL``
    Mirror base URL; models are fetched from ``<base>/<filename>``.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path
from typing import Final, Literal

from .errors import (
    ModelDownloadError,
    ModelError,
    ModelIntegrityError,
    ModelNotFoundError,
)

__all__ = [
    "AUX_MODELS",
    "MODELS",
    "MODEL_RELEASE",
    "ModelSpec",
    "PronType",
    "bin_path",
    "cache_dir",
    "download_model",
    "ensure_model",
    "ensure_model_bin",
    "is_cached",
    "model_path",
    "resolve_model",
    "verify_model",
]

MODEL_RELEASE: Final = "models-20261223"
_DEFAULT_PROJECT: Final = "google/mecari"
_DEFAULT_BASE_URL: Final = (
    f"https://github.com/{_DEFAULT_PROJECT}/releases/download/{MODEL_RELEASE}"
)

PronType = Literal["readings", "prons", "tenji"]

# Tunables. Module-level so tests (and unusual deployments) can adjust them.
#: Number of retries after the first failed attempt (total attempts = 1 + retries).
DOWNLOAD_RETRIES: int = 3
#: Base of the exponential backoff in seconds (waits base, 2*base, 4*base, ...).
RETRY_BACKOFF: float = 1.0
#: Socket timeout in seconds for connecting and for each read.
DOWNLOAD_TIMEOUT: float = 60.0
#: Maximum number of seconds to wait for another process' download lock.
LOCK_TIMEOUT: float = 1800.0
#: Read size for downloading and hashing.
_CHUNK_SIZE: Final = 1 << 20
_LOCK_POLL_INTERVAL: Final = 0.1
_ALLOWED_SCHEMES: Final = frozenset({"http", "https", "file"})
#: 4xx statuses that are worth retrying (timeout, too early, rate limited).
_RETRYABLE_HTTP_STATUS: Final = frozenset({408, 425, 429})
_HTTP_SERVER_ERROR: Final = 500


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Static description of a released Mecari model."""

    name: str
    filename: str
    sha256: str
    size: int
    url: str
    pron_type: PronType
    has_pitch_accent: bool
    #: Size and SHA-256 of the uncompressed FlatBuffer (the .bin inside the .bin.xz),
    #: measured from the verified release files. None: no uncompressed cache.
    bin_size: int | None = None
    bin_sha256: str | None = None
    #: "analyzer" (a model for :class:`pymecari.Analyzer`) or the auxiliary model it
    #: is ("pron_aligner"); ``pron_type`` / ``has_pitch_accent`` mean nothing for the latter.
    kind: str = "analyzer"
    #: Release tag and repository that provide this artifact.  These defaults
    #: preserve the constructor and cache layout used by pre-0.5 callers.
    release: str = MODEL_RELEASE
    project: str = _DEFAULT_PROJECT
    #: Optional cache namespace for artifacts from a different repository.  A
    #: ``None`` namespace keeps the historical ``models/<release>/`` layout.
    cache_namespace: str | None = None

    @property
    def is_compressed(self) -> bool:
        """Whether the release artifact is an XZ-compressed model.

        Mecari releases have historically used ``.bin.xz`` artifacts, but newer
        releases may publish the FlatBuffer directly as ``.bin``.  Deriving this
        from the filename keeps the existing :class:`ModelSpec` constructor and
        the public model metadata backward compatible.
        """
        return self.filename.endswith(".xz")


def _spec(  # noqa: PLR0913, PLR0917
    name: str,
    sha256: str,
    size: int,
    pron_type: PronType,
    has_pitch_accent: bool,
    bin_size: int | None = None,
    bin_sha256: str | None = None,
    *,
    filename: str | None = None,
    release: str = MODEL_RELEASE,
    project: str = _DEFAULT_PROJECT,
    cache_namespace: str | None = None,
) -> ModelSpec:
    filename = filename or f"mecari_{name}.bin.xz"
    return ModelSpec(
        name=name,
        filename=filename,
        sha256=sha256,
        size=size,
        url=f"https://github.com/{project}/releases/download/{release}/{filename}",
        pron_type=pron_type,
        has_pitch_accent=has_pitch_accent,
        bin_size=bin_size,
        bin_sha256=bin_sha256,
        release=release,
        project=project,
        cache_namespace=cache_namespace,
    )


MODELS: dict[str, ModelSpec] = {
    s.name: s
    for s in (
        _spec(
            "readings",
            "136fd0e0f759f86e44c90d97f07d3d6694405985ef401460b34ff13cc86068b3",
            17814192,
            "readings",
            False,
            17814192,
            "136fd0e0f759f86e44c90d97f07d3d6694405985ef401460b34ff13cc86068b3",
            filename="mecari_readings.bin",
        ),
        _spec(
            "readings_pitch",
            "dd09fba8916d40eff1c0690c7c7e76ed352d993841f28f48bd176e2d527f61ea",
            29896240,
            "readings",
            True,
            29896240,
            "dd09fba8916d40eff1c0690c7c7e76ed352d993841f28f48bd176e2d527f61ea",
            filename="mecari_readings_pitch.bin",
        ),
        _spec(
            "prons",
            "f9f5d9151098537258e5b6f6f7287a9bba045c537b25f6841f155aab254cea63",
            17806848,
            "prons",
            False,
            17806848,
            "f9f5d9151098537258e5b6f6f7287a9bba045c537b25f6841f155aab254cea63",
            filename="mecari_prons.bin",
        ),
        _spec(
            "prons_pitch",
            "68955f7727927082857a9aa70e67cd40dfe916f0de6379a8996146db7a1031b9",
            31335104,
            "prons",
            True,
            31335104,
            "68955f7727927082857a9aa70e67cd40dfe916f0de6379a8996146db7a1031b9",
            filename="mecari_prons_pitch.bin",
        ),
        _spec(
            "tenji",
            "bffd8bcc0a4df0cf92d6f44b0c5e5b206e4fd532e7f493dc8912e54eb28a7125",
            15419296,
            "tenji",
            False,
            15419296,
            "bffd8bcc0a4df0cf92d6f44b0c5e5b206e4fd532e7f493dc8912e54eb28a7125",
            filename="mecari_tenji.bin",
        ),
    )
}


#: Auxiliary models (not for :class:`pymecari.Analyzer`).
#: ``pron_aligner`` is used by :class:`pymecari.PronAligner`; the standalone
#: foreign-to-kana model is retained for explicit model inspection and future
#: native paths.  ``tenji_whitespace`` belongs to the separate google/tenji
#: release and therefore gets its own cache namespace.
AUX_MODELS: dict[str, ModelSpec] = {
    "pron_aligner": ModelSpec(
        name="pron_aligner",
        filename="mecari_pron_aligner.bin",
        sha256="f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918",
        size=556696,
        url=f"{_DEFAULT_BASE_URL}/mecari_pron_aligner.bin",
        pron_type="prons",
        has_pitch_accent=False,
        kind="pron_aligner",
        bin_size=556696,
        bin_sha256="f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918",
    ),
    "foreign_to_kana": ModelSpec(
        name="foreign_to_kana",
        filename="mecari_foreign_to_kana.bin",
        sha256="1e84189d7b74b5e32adafb0ef6f60ec3cc80fa18324a8b7f3c72a2b59c6d758a",
        size=1885512,
        url=f"{_DEFAULT_BASE_URL}/mecari_foreign_to_kana.bin",
        pron_type="prons",
        has_pitch_accent=False,
        bin_size=1885512,
        bin_sha256="1e84189d7b74b5e32adafb0ef6f60ec3cc80fa18324a8b7f3c72a2b59c6d758a",
        kind="foreign_to_kana",
    ),
    "tenji_whitespace": ModelSpec(
        name="tenji_whitespace",
        filename="ja_tenji_whitespace.bin",
        sha256="8affe6b4b2e150c27d2a253635d698f6243c747f01b5fb174559274674f494ed",
        size=2392672,
        url="https://github.com/google/tenji/releases/download/models-20261222/ja_tenji_whitespace.bin",
        pron_type="tenji",
        has_pitch_accent=False,
        bin_size=2392672,
        bin_sha256="8affe6b4b2e150c27d2a253635d698f6243c747f01b5fb174559274674f494ed",
        kind="tenji_whitespace",
        release="models-20261222",
        project="google/tenji",
        cache_namespace="google-tenji",
    ),
}


# --------------------------------------------------------------------------- resolution


def resolve_model(name: str | ModelSpec) -> ModelSpec:
    """Return the :class:`ModelSpec` for ``name``.

    Accepts a key of :data:`MODELS` (``"prons_pitch"``), the file stem
    (``"mecari_prons_pitch"``) or the file name (``"mecari_prons_pitch.bin.xz"``).
    A :class:`ModelSpec` is returned unchanged. Unknown names raise ``ValueError``.
    """
    if isinstance(name, ModelSpec):
        return name
    if not isinstance(name, str):
        raise TypeError(f"model name must be a str or ModelSpec, not {type(name).__name__}")
    spec = MODELS.get(name) or AUX_MODELS.get(name)
    if spec is not None:
        return spec
    for candidate in (*MODELS.values(), *AUX_MODELS.values()):
        stem = candidate.filename.removesuffix(".xz").removesuffix(".bin")
        # Accept both release layouts for the same logical model.  This is
        # useful when a caller stores a model name from a newer uncompressed
        # release while still passing the traditional .bin.xz spelling.
        aliases = {
            candidate.filename,
            stem,
            stem + ".bin",
            stem + ".bin.xz",
        }
        if name in aliases:
            return candidate
    known = ", ".join([*sorted(MODELS), *sorted(AUX_MODELS)])
    raise ValueError(f"unknown model {name!r}; known models: {known}")


# --------------------------------------------------------------------------- paths


def cache_dir() -> Path:
    """Return the pymecari cache root (not created).

    ``PYMECARI_CACHE_DIR`` > ``$XDG_CACHE_HOME/pymecari`` > platform default
    (``%LOCALAPPDATA%\\pymecari\\Cache`` on Windows, ``~/.cache/pymecari`` elsewhere).
    """
    env = os.environ.get("PYMECARI_CACHE_DIR")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg and os.path.isabs(xdg):
        return Path(xdg) / "pymecari"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "pymecari" / "Cache"
    else:
        return Path.home() / ".cache" / "pymecari"


def model_path(name: str | ModelSpec = "prons_pitch") -> Path:
    """Return where the model is (or would be) cached."""
    spec = resolve_model(name)
    root = cache_dir() / "models"
    if spec.cache_namespace:
        root /= spec.cache_namespace
    return root / spec.release / spec.filename


def bin_path(name: str | ModelSpec = "prons_pitch") -> Path:
    """Where the uncompressed copy of the model is (or would be) cached."""
    path = model_path(name)
    return path.with_name(path.name.removesuffix(".xz"))


def is_cached(name: str | ModelSpec = "prons_pitch") -> bool:
    """Return True if the model file exists with the expected size.

    This is a cheap check (no hashing); :func:`ensure_model` verifies the SHA-256.
    """
    spec = resolve_model(name)
    try:
        return model_path(spec).stat().st_size == spec.size
    except OSError:
        return False


# --------------------------------------------------------------------------- verification


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model(path: str | os.PathLike[str], sha256: str, *, size: int | None = None) -> None:
    """Check that ``path`` has the given SHA-256 (and ``size`` if given).

    Raises :class:`ModelNotFoundError` if the file does not exist and
    :class:`ModelIntegrityError` on any mismatch.
    """
    p = Path(path)
    try:
        actual_size = p.stat().st_size
    except FileNotFoundError:
        raise ModelNotFoundError(f"model file not found: {p}") from None
    if size is not None and actual_size != size:
        raise ModelIntegrityError(
            f"size mismatch for {p}: expected {size} bytes, got {actual_size}"
        )
    actual = _sha256_file(p)
    if actual.lower() != sha256.lower():
        raise ModelIntegrityError(
            f"SHA-256 mismatch for {p}: expected {sha256.lower()}, got {actual}"
        )


def _marker_path(path: Path) -> Path:
    return path.with_name(path.name + ".verified")


def _write_marker(path: Path, spec: ModelSpec) -> None:
    """Record that ``path`` (as it is now) matches ``spec``. Best effort."""
    marker = _marker_path(path)
    tmp = marker.with_name(f"{marker.name}.{os.getpid()}.tmp")
    try:
        st = path.stat()
        payload = {
            "filename": spec.filename,
            "release": spec.release,
            "project": spec.project,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "sha256": spec.sha256,
        }
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, marker)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _remove_marker(path: Path) -> None:
    with contextlib.suppress(OSError):
        _marker_path(path).unlink()


def _marker_matches(path: Path, spec: ModelSpec, st: os.stat_result) -> bool:
    try:
        data = json.loads(_marker_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(data, dict)
        and data.get("filename") == spec.filename
        and data.get("release") == spec.release
        and data.get("project") == spec.project
        and data.get("size") == st.st_size
        and data.get("mtime_ns") == st.st_mtime_ns
        and data.get("sha256") == spec.sha256
    )


def _is_valid_cached(path: Path, spec: ModelSpec, *, use_marker: bool = False) -> bool | None:
    """Return None if missing, True if size+SHA-256 match, False if corrupted.

    ``use_marker`` is retained for compatibility with internal callers, but a
    marker is metadata only and never an integrity shortcut. The cache file is
    always hashed before it can be returned to the native loader: a local cache
    writer can replace a same-sized file and preserve its mtime and marker.
    """
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if st.st_size != spec.size:
        return False
    try:
        ok = _sha256_file(path) == spec.sha256
    except OSError:
        return False
    if ok:
        _write_marker(path, spec)
    return ok


# --------------------------------------------------------------------------- locking


@contextlib.contextmanager
def _file_lock(lock_path: Path, timeout: float) -> Iterator[None]:
    """Exclusive inter-process lock on ``lock_path`` (created if needed)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _try_lock(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ModelDownloadError(
                        f"timed out after {timeout:g}s waiting for lock {lock_path}"
                    ) from None
                time.sleep(_LOCK_POLL_INTERVAL)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        with contextlib.suppress(OSError):
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


# --------------------------------------------------------------------------- download


class _RetryableDownloadError(ModelDownloadError):
    """Transient failure; the download may be retried."""


def _offline(offline: bool | None) -> bool:
    if offline is not None:
        return offline
    value = os.environ.get("PYMECARI_OFFLINE", "").strip().lower()
    return value in ("1", "true", "yes", "on")


def _download_url(spec: ModelSpec) -> str:
    base = os.environ.get("PYMECARI_MODEL_BASE_URL")
    url = f"{base.rstrip('/')}/{spec.filename}" if base else spec.url
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ModelDownloadError(f"unsupported URL scheme {scheme!r} in {url!r}")
    return url


def _check_final_url(url: str, response: object) -> None:
    """Reject a redirect that downgrades an HTTPS model URL.

    Explicit ``http`` and ``file`` mirrors remain supported.  ``urlopen``
    follows redirects before returning, so checking only the configured URL is
    insufficient for HTTPS callers.
    """
    initial_scheme = urllib.parse.urlsplit(url).scheme.lower()
    geturl = getattr(response, "geturl", None)
    final_url = geturl() if callable(geturl) else url
    final_scheme = urllib.parse.urlsplit(final_url).scheme.lower()
    if final_scheme not in _ALLOWED_SCHEMES:
        raise ModelDownloadError(f"unsupported redirect scheme {final_scheme!r} for {url!r}")
    if initial_scheme == "https" and final_scheme != "https":
        raise ModelDownloadError(
            f"refusing HTTPS model download redirected to {final_scheme!r}: {final_url!r}"
        )


def _user_agent() -> str:
    try:
        v = _pkg_version("pymecari")
    except PackageNotFoundError:
        v = "0+unknown"
    return f"pymecari/{v}"


class _Progress:
    def __init__(self, enabled: bool, filename: str, total: int) -> None:
        self.enabled = enabled
        self.filename = filename
        self.total = total
        self._last_pct = -1

    def update(self, done: int) -> None:
        if not self.enabled:
            return
        pct = done * 100 // self.total if self.total else 100
        if pct == self._last_pct:
            return
        self._last_pct = pct
        sys.stderr.write(
            f"\rpymecari: downloading {self.filename} "
            f"{done / 1e6:.1f}/{self.total / 1e6:.1f} MB ({pct}%)"
        )
        sys.stderr.flush()

    def finish(self) -> None:
        if self.enabled and self._last_pct >= 0:
            sys.stderr.write("\n")
            sys.stderr.flush()


def _fetch_once(url: str, tmp: Path, spec: ModelSpec, progress: _Progress) -> None:
    """One download attempt of ``url`` into ``tmp``, verifying size and SHA-256."""
    request = urllib.request.Request(url, headers={"User-Agent": _user_agent()})
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
            _check_final_url(url, response)
            length = response.headers.get("Content-Length")
            if length is not None:
                try:
                    declared = int(length)
                except ValueError:
                    declared = -1
                if declared != spec.size:
                    raise ModelDownloadError(
                        f"unexpected Content-Length for {url}: {length} "
                        f"(expected {spec.size} bytes)"
                    )
            digest = hashlib.sha256()
            received = 0
            with tmp.open("wb") as out:
                while chunk := response.read(_CHUNK_SIZE):
                    received += len(chunk)
                    if received > spec.size:
                        raise ModelDownloadError(
                            f"download of {url} exceeded the expected size of {spec.size} bytes"
                        )
                    digest.update(chunk)
                    out.write(chunk)
                    progress.update(received)
    except urllib.error.HTTPError as e:
        message = f"HTTP {e.code} while downloading {url}"
        if e.code in _RETRYABLE_HTTP_STATUS or e.code >= _HTTP_SERVER_ERROR:
            raise _RetryableDownloadError(message) from e
        raise ModelDownloadError(message) from e
    except ModelDownloadError:
        raise
    except (OSError, http.client.HTTPException) as e:
        # URLError, socket timeouts, connection resets, IncompleteRead, ...
        raise _RetryableDownloadError(f"error while downloading {url}: {e!r}") from e
    if received != spec.size:
        raise _RetryableDownloadError(
            f"download of {url} was truncated: got {received} of {spec.size} bytes"
        )
    if digest.hexdigest() != spec.sha256:
        raise ModelIntegrityError(
            f"SHA-256 mismatch for {url}: expected {spec.sha256}, got {digest.hexdigest()}"
        )


def _unlink_quietly(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()


def _download_to(spec: ModelSpec, dest: Path, *, progress: bool) -> None:
    """Download ``spec`` to a temporary file and atomically move it to ``dest``.

    The caller must hold the download lock for ``dest``.
    """
    url = _download_url(spec)
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.part")
    attempts = 1 + max(0, DOWNLOAD_RETRIES)
    last: ModelDownloadError | None = None
    for attempt in range(attempts):
        bar = _Progress(progress, spec.filename, spec.size)
        try:
            _fetch_once(url, tmp, spec, bar)
        except _RetryableDownloadError as e:
            last = e
        except BaseException:
            _unlink_quietly(tmp)
            raise
        else:
            break
        finally:
            bar.finish()
        _unlink_quietly(tmp)
        if attempt + 1 < attempts:
            time.sleep(RETRY_BACKOFF * (2**attempt))
    else:
        raise ModelDownloadError(
            f"failed to download {spec.filename} after {attempts} attempt(s): {last}"
        ) from last
    try:
        _remove_marker(dest)
        os.replace(tmp, dest)
    except OSError as e:
        _unlink_quietly(tmp)
        raise ModelDownloadError(f"could not move downloaded model to {dest}: {e}") from e
    _write_marker(dest, spec)


def _locked_download(spec: ModelSpec, dest: Path, *, force: bool, progress: bool) -> Path:
    """Download under the inter-process lock, re-checking the cache once locked."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(dest.with_name(dest.name + ".lock"), LOCK_TIMEOUT):
        if not force and _is_valid_cached(dest, spec):
            # Another process finished the download while we were waiting.
            return dest
        _remove_marker(dest)
        _unlink_quietly(dest)
        _download_to(spec, dest, progress=progress)
    return dest


# --------------------------------------------------------------------------- public API


def ensure_model(
    name: str | ModelSpec = "prons_pitch",
    *,
    offline: bool | None = None,
    progress: bool = False,
) -> Path:
    """Return the path of a verified cached model, downloading it if needed.

    The cached file is checked for size and SHA-256 on every access. The
    ``.verified`` sidecar records provenance and diagnostics but is not trusted
    as an integrity boundary. A corrupted file is deleted and downloaded again.

    ``offline=None`` follows ``PYMECARI_OFFLINE``. When offline, a missing model raises
    :class:`ModelNotFoundError` and a corrupted one :class:`ModelIntegrityError`.
    """
    spec = resolve_model(name)
    path = model_path(spec)
    state = _is_valid_cached(path, spec)
    if state:
        return path
    if _offline(offline):
        if state is None:
            raise ModelNotFoundError(
                f"model {spec.name!r} is not cached at {path} and downloads are disabled "
                "(offline mode / PYMECARI_OFFLINE)"
            )
        raise ModelIntegrityError(
            f"cached model {path} is corrupted (size or SHA-256 mismatch) and downloads "
            "are disabled (offline mode / PYMECARI_OFFLINE)"
        )
    return _locked_download(spec, path, force=False, progress=progress)


def _is_valid_bin_cached(path: Path, spec: ModelSpec) -> bool:
    """Return whether an uncompressed cache has the pinned bytes.

    The uncompressed sidecar is mmap'd by the native engine, so a same-sized
    stale or corrupted file must not be accepted as a valid mmap candidate.
    Keep this check local to the sidecar path; a ``.bin`` release artifact is
    validated by :func:`ensure_model` instead.
    """
    if spec.bin_size is None or spec.bin_sha256 is None:
        return False
    try:
        if path.stat().st_size != spec.bin_size:
            return False
        return _sha256_file(path) == spec.bin_sha256
    except OSError:
        return False


def ensure_model_bin(  # noqa: PLR0911
    name: str | ModelSpec = "prons_pitch",
    *,
    offline: bool | None = None,
    progress: bool = False,
) -> Path | None:
    """Return the path of the uncompressed model (``mecari_<name>.bin``), creating it once.

    The ``.bin`` is decompressed from the verified ``.bin.xz`` (downloaded if needed,
    as in :func:`ensure_model`), checked against the pinned size and SHA-256 of the
    uncompressed FlatBuffer, and written atomically next to it. Loading it with a
    memory mapping skips XZ decompression and lets processes share one copy of the
    model (see :class:`pymecari.Analyzer`). The caller must still verify the SHA-256
    of the bytes it maps (:attr:`ModelSpec.bin_sha256`): this function only checks
    the size of an existing ``.bin``.

    Returns ``None`` (use the ``.bin.xz``) when the model has no pinned uncompressed
    hash, the :mod:`lzma` module is missing, or the cache directory is not writable.
    """
    spec = resolve_model(name)

    # A release may already contain the uncompressed FlatBuffer.  In that case
    # the model artifact and the mmap target are the same path.  Calling
    # ``lzma.open(path)`` here would read and overwrite the same file, so return
    # the verified release artifact through the normal download/cache path.
    if not spec.is_compressed:
        return ensure_model(spec, offline=offline, progress=progress)

    if spec.bin_size is None or spec.bin_sha256 is None:
        return None
    path = bin_path(spec)
    if _is_valid_bin_cached(path, spec):
        return path
    xz = ensure_model(spec, offline=offline, progress=progress)
    try:
        import lzma  # noqa: PLC0415 - optional in some Python builds
    except ImportError:
        return None
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with _file_lock(path.with_name(path.name + ".lock"), LOCK_TIMEOUT):
            if _is_valid_bin_cached(path, spec):
                return path
            digest = hashlib.sha256()
            size = 0
            with lzma.open(xz) as src, open(tmp, "wb") as dst:
                while chunk := src.read(1 << 20):
                    size += len(chunk)
                    if size > spec.bin_size:
                        break
                    digest.update(chunk)
                    dst.write(chunk)
            if size != spec.bin_size or digest.hexdigest() != spec.bin_sha256:
                raise ModelIntegrityError(
                    f"uncompressed {xz.name} does not match the pinned size/SHA-256"
                )
            os.replace(tmp, path)
    except (EOFError, OSError, ModelError, lzma.LZMAError):
        return None
    finally:
        _unlink_quietly(tmp)
    return path


def download_model(
    name: str | ModelSpec = "prons_pitch",
    *,
    force: bool = False,
    progress: bool = False,
    offline: bool | None = None,
) -> Path:
    """Download the model into the cache (if needed) and return its path.

    Without ``force`` an already cached, valid model is not downloaded again.
    With ``force`` the model is always downloaded again. ``offline=None`` follows
    ``PYMECARI_OFFLINE``; in offline mode this behaves like :func:`ensure_model`
    without network access, and ``force=True`` raises :class:`ModelDownloadError`.
    """
    spec = resolve_model(name)
    if not force:
        return ensure_model(spec, offline=offline, progress=progress)
    if _offline(offline):
        raise ModelDownloadError(
            f"cannot download model {spec.name!r}: offline mode (PYMECARI_OFFLINE)"
        )
    return _locked_download(spec, model_path(spec), force=True, progress=progress)
