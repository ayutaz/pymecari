"""Unit tests of pymecari.models (no network, no real model files).

A local ``http.server`` on 127.0.0.1 plays the role of the release server.
"""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pymecari import models
from pymecari.errors import (
    ModelDownloadError,
    ModelError,
    ModelIntegrityError,
    ModelNotFoundError,
)
from pymecari.models import ModelSpec

# --------------------------------------------------------------------------- fake server


@dataclass
class Route:
    body: bytes
    #: Statuses returned (one per request) before the body is served.
    fail_statuses: list[int] = field(default_factory=list)
    #: Content-Length header; "auto" = len(body), None = omitted (close-delimited body).
    content_length: int | str | None = "auto"
    #: Send only this many bytes of the body, then close the connection.
    send_bytes: int | None = None
    #: Seconds to sleep before answering.
    delay: float = 0.0


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    routes: dict[str, Route]
    hits: dict[str, int]
    state_lock: threading.Lock

    def handle_error(self, request: object, client_address: object) -> None:
        pass  # client disconnects are expected in some tests


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        srv = self.server
        with srv.state_lock:
            srv.hits[self.path] = srv.hits.get(self.path, 0) + 1
            route = srv.routes.get(self.path)
            status = route.fail_statuses.pop(0) if route and route.fail_statuses else None
        if route is None:
            self.send_error(404)
            return
        if route.delay:
            time.sleep(route.delay)
        if status is not None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if route.content_length == "auto":
            self.send_header("Content-Length", str(len(route.body)))
        elif route.content_length is not None:
            self.send_header("Content-Length", str(route.content_length))
        self.end_headers()
        data = route.body if route.send_bytes is None else route.body[: route.send_bytes]
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except OSError:
            pass
        self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        pass


@dataclass
class FakeServer:
    base_url: str
    routes: dict[str, Route]
    hits: dict[str, int]

    def add(self, spec: ModelSpec, route: Route) -> None:
        self.routes["/m/" + spec.filename] = route

    def count(self, spec: ModelSpec) -> int:
        return self.hits.get("/m/" + spec.filename, 0)

    def spec(self, body: bytes, name: str = "tiny", *, route: Route | None = None) -> ModelSpec:
        """Create a spec for ``body`` served at ``/m/<filename>``."""
        spec = ModelSpec(
            name=name,
            filename=f"mecari_{name}.bin.xz",
            sha256=hashlib.sha256(body).hexdigest(),
            size=len(body),
            url=f"{self.base_url}/m/mecari_{name}.bin.xz",
            pron_type="prons",
            has_pitch_accent=True,
        )
        self.add(spec, route if route is not None else Route(body))
        return spec


BODY = bytes(range(256)) * 300 + b"tail"  # ~77 KB of non-trivial bytes


@pytest.fixture
def server() -> Iterator[FakeServer]:
    httpd = _Server(("127.0.0.1", 0), _Handler)
    httpd.routes = {}
    httpd.hits = {}
    httpd.state_lock = threading.Lock()
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05})
    thread.daemon = True
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        yield FakeServer(f"http://{host!s}:{port}", httpd.routes, httpd.hits)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated cache dir, no proxies, fast retries."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(cache))
    for var in ("PYMECARI_OFFLINE", "PYMECARI_MODEL_BASE_URL", "XDG_CACHE_HOME"):
        monkeypatch.delenv(var, raising=False)
    for var in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setattr(models, "DOWNLOAD_RETRIES", 3)
    monkeypatch.setattr(models, "RETRY_BACKOFF", 0.0)
    monkeypatch.setattr(models, "DOWNLOAD_TIMEOUT", 5.0)
    monkeypatch.setattr(models, "LOCK_TIMEOUT", 10.0)
    return cache


def _leftovers(path: Path) -> list[str]:
    return sorted(p.name for p in path.parent.glob("*.part"))


# --------------------------------------------------------------------------- static data


def test_models_table() -> None:
    assert models.MODEL_RELEASE == "models-20261223"
    assert set(models.MODELS) == {"readings", "readings_pitch", "prons", "prons_pitch", "tenji"}
    for key, spec in models.MODELS.items():
        assert spec.name == key
        assert spec.filename == f"mecari_{key}.bin"
        assert len(spec.sha256) == 64
        assert int(spec.sha256, 16) >= 0
        assert spec.size > 10_000_000
        assert spec.size == spec.bin_size
        assert spec.sha256 == spec.bin_sha256
        assert spec.is_compressed is False
        assert spec.url == (
            "https://github.com/google/mecari/releases/download/models-20261223/" + spec.filename
        )
        assert spec.has_pitch_accent == key.endswith("_pitch")
    assert models.MODELS["readings_pitch"].pron_type == "readings"
    assert models.MODELS["prons"].pron_type == "prons"
    assert models.MODELS["tenji"].pron_type == "tenji"
    pp = models.MODELS["prons_pitch"]
    assert pp.size == 31335104
    assert pp.sha256 == "68955f7727927082857a9aa70e67cd40dfe916f0de6379a8996146db7a1031b9"


def test_spec_is_frozen() -> None:
    with pytest.raises(AttributeError):
        models.MODELS["prons"].size = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    "alias",
    ["prons_pitch", "mecari_prons_pitch", "mecari_prons_pitch.bin", "mecari_prons_pitch.bin.xz"],
)
def test_resolve_aliases(alias: str) -> None:
    assert models.resolve_model(alias) is models.MODELS["prons_pitch"]


def test_resolve_passes_spec_through(server: FakeServer) -> None:
    spec = server.spec(BODY)
    assert models.resolve_model(spec) is spec


def test_resolve_unknown_lists_known_names() -> None:
    with pytest.raises(ValueError, match="unknown model") as info:
        models.resolve_model("nope")
    for key in models.MODELS:
        assert key in str(info.value)
    with pytest.raises(ValueError, match="unknown model"):
        models.model_path("pron_pitch")


def test_import_does_not_touch_network() -> None:
    code = textwrap.dedent(
        """
        import socket
        def boom(*a, **k):
            raise SystemExit("network used at import time")
        socket.socket.connect = boom
        socket.create_connection = boom
        socket.getaddrinfo = boom
        import pymecari.models
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, proc.stderr


# --------------------------------------------------------------------------- cache dir


def test_cache_dir_env_override(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert models.cache_dir() == env
    other = tmp_path / "other"
    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(other))
    assert models.cache_dir() == other  # read on every call
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert models.cache_dir() == other  # PYMECARI_CACHE_DIR wins


def test_cache_dir_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYMECARI_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert models.cache_dir() == tmp_path / "xdg" / "pymecari"
    assert models.model_path("prons") == (
        tmp_path / "xdg" / "pymecari" / "models" / "models-20261223" / "mecari_prons.bin"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX default location")
def test_cache_dir_posix_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYMECARI_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", "relative/ignored")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert models.cache_dir() == tmp_path / "home" / ".cache" / "pymecari"


def test_cache_dir_windows_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYMECARI_CACHE_DIR")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert models.cache_dir() == tmp_path / "local" / "pymecari" / "Cache"


def test_model_path_layout(env: Path) -> None:
    expected = env / "models" / "models-20261223" / "mecari_prons_pitch.bin"
    assert models.model_path("prons_pitch") == expected
    assert models.model_path() == expected
    assert models.model_path("mecari_prons_pitch.bin") == expected
    assert models.model_path("mecari_prons_pitch.bin.xz") == expected


def test_explicit_legacy_spec_keeps_its_release_layout(env: Path) -> None:
    legacy = ModelSpec(
        name="legacy",
        filename="mecari_legacy.bin.xz",
        sha256="0" * 64,
        size=1,
        url="https://github.com/google/mecari/releases/download/models-20261217/mecari_legacy.bin.xz",
        pron_type="prons",
        has_pitch_accent=False,
        release="models-20261217",
    )
    assert models.model_path(legacy) == (
        env / "models" / "models-20261217" / "mecari_legacy.bin.xz"
    )
    assert not models.is_cached("prons_pitch")


# --------------------------------------------------------------------------- verify_model


def test_verify_model(tmp_path: Path) -> None:
    f = tmp_path / "m.bin"
    f.write_bytes(BODY)
    digest = hashlib.sha256(BODY).hexdigest()
    models.verify_model(f, digest)
    models.verify_model(str(f), digest.upper(), size=len(BODY))
    with pytest.raises(ModelIntegrityError, match="SHA-256"):
        models.verify_model(f, "0" * 64)
    with pytest.raises(ModelIntegrityError, match="size"):
        models.verify_model(f, digest, size=len(BODY) + 1)
    with pytest.raises(ModelNotFoundError):
        models.verify_model(tmp_path / "missing", digest)


# --------------------------------------------------------------------------- downloads


def test_download_success_and_reuse(server: FakeServer) -> None:
    spec = server.spec(BODY)
    path = models.ensure_model(spec)
    assert path == models.model_path(spec)
    assert path.read_bytes() == BODY
    assert server.count(spec) == 1
    assert models.is_cached(spec)
    assert _leftovers(path) == []
    marker = json.loads(path.with_name(path.name + ".verified").read_text())
    st = path.stat()
    assert marker == {
        "filename": spec.filename,
        "release": spec.release,
        "project": spec.project,
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "sha256": spec.sha256,
    }
    # Cached: no further request.
    assert models.ensure_model(spec) == path
    assert models.download_model(spec) == path
    assert server.count(spec) == 1


def test_download_force(server: FakeServer) -> None:
    spec = server.spec(BODY)
    models.download_model(spec)
    path = models.download_model(spec, force=True)
    assert path.read_bytes() == BODY
    assert server.count(spec) == 2


def test_base_url_override(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    good = server.spec(BODY)
    spec = ModelSpec(**{**_fields(good), "url": "http://127.0.0.1:9/unreachable"})
    monkeypatch.setenv("PYMECARI_MODEL_BASE_URL", server.base_url + "/m/")
    assert models.ensure_model(spec).read_bytes() == BODY
    assert server.count(spec) == 1


def test_unsupported_scheme(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = server.spec(BODY)
    monkeypatch.setenv("PYMECARI_MODEL_BASE_URL", "ftp://example.invalid/m")
    with pytest.raises(ModelDownloadError, match="scheme"):
        models.ensure_model(spec)


def test_http_404_is_not_retried(server: FakeServer) -> None:
    spec = server.spec(BODY)
    server.routes.clear()
    with pytest.raises(ModelDownloadError, match="404") as info:
        models.ensure_model(spec)
    assert isinstance(info.value, ModelError)
    assert server.count(spec) == 1
    path = models.model_path(spec)
    assert not path.exists()
    assert _leftovers(path) == []


def test_retry_after_server_error(server: FakeServer) -> None:
    spec = server.spec(BODY, route=Route(BODY, fail_statuses=[500]))
    assert models.ensure_model(spec).read_bytes() == BODY
    assert server.count(spec) == 2


def test_retry_exhausted(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "DOWNLOAD_RETRIES", 2)
    spec = server.spec(BODY, route=Route(BODY, fail_statuses=[503, 503, 503, 503]))
    with pytest.raises(ModelDownloadError, match="3 attempt"):
        models.ensure_model(spec)
    assert server.count(spec) == 3


def test_retry_backoff_is_exponential(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(models.time, "sleep", sleeps.append)
    monkeypatch.setattr(models, "RETRY_BACKOFF", 0.5)
    spec = server.spec(BODY, route=Route(BODY, fail_statuses=[502, 502, 502]))
    models.ensure_model(spec)
    assert sleeps == [0.5, 1.0, 2.0]
    assert server.count(spec) == 4


def test_truncated_download(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "DOWNLOAD_RETRIES", 1)
    spec = server.spec(BODY, route=Route(BODY, send_bytes=len(BODY) // 2))
    with pytest.raises(ModelDownloadError):
        models.ensure_model(spec)
    assert server.count(spec) == 2  # truncation is transient -> retried
    path = models.model_path(spec)
    assert not path.exists()
    assert _leftovers(path) == []


def test_hash_mismatch(server: FakeServer) -> None:
    spec = server.spec(BODY)
    bad = bytearray(BODY)
    bad[100] ^= 0xFF
    server.add(spec, Route(bytes(bad)))
    with pytest.raises(ModelIntegrityError, match="SHA-256"):
        models.ensure_model(spec)
    path = models.model_path(spec)
    assert not path.exists()
    assert _leftovers(path) == []


def test_content_length_mismatch(server: FakeServer) -> None:
    spec = server.spec(BODY, route=Route(BODY, content_length=len(BODY) + 1))
    with pytest.raises(ModelDownloadError, match="Content-Length"):
        models.ensure_model(spec)
    assert server.count(spec) == 1
    assert not models.model_path(spec).exists()


def test_size_limit_without_content_length(server: FakeServer) -> None:
    spec = server.spec(BODY)
    server.add(spec, Route(BODY + b"x" * 5000, content_length=None))
    with pytest.raises(ModelDownloadError, match="exceeded"):
        models.ensure_model(spec)
    path = models.model_path(spec)
    assert not path.exists()
    assert _leftovers(path) == []


def test_body_without_content_length_ok(server: FakeServer) -> None:
    spec = server.spec(BODY, route=Route(BODY, content_length=None))
    assert models.ensure_model(spec).read_bytes() == BODY


def test_socket_timeout(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "DOWNLOAD_TIMEOUT", 0.2)
    monkeypatch.setattr(models, "DOWNLOAD_RETRIES", 0)
    spec = server.spec(BODY, route=Route(BODY, delay=1.0))
    with pytest.raises(ModelDownloadError):
        models.ensure_model(spec)


def test_progress_output(server: FakeServer, capsys: pytest.CaptureFixture[str]) -> None:
    spec = server.spec(BODY)
    models.download_model(spec, progress=True)
    err = capsys.readouterr().err
    assert "mecari_tiny.bin.xz" in err
    assert "100%" in err


# --------------------------------------------------------------------------- cache verification


def test_corrupted_cache_is_redownloaded(server: FakeServer) -> None:
    spec = server.spec(BODY)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\0" * len(BODY))  # right size, wrong content
    assert models.is_cached(spec)  # cheap check only
    assert models.ensure_model(spec).read_bytes() == BODY
    assert server.count(spec) == 1


def test_wrong_size_cache_is_redownloaded(server: FakeServer) -> None:
    spec = server.spec(BODY)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(BODY[:10])
    assert not models.is_cached(spec)
    assert models.ensure_model(spec).read_bytes() == BODY
    assert server.count(spec) == 1


def test_corrupted_cache_offline(server: FakeServer) -> None:
    spec = server.spec(BODY)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\0" * len(BODY))
    with pytest.raises(ModelIntegrityError):
        models.ensure_model(spec, offline=True)
    assert server.count(spec) == 0


def test_verified_marker_never_skips_hash(
    server: FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = server.spec(BODY)
    path = models.ensure_model(spec)
    marker = path.with_name(path.name + ".verified")
    calls: list[Path] = []
    real = models._sha256_file

    def counting(p: Path) -> str:
        calls.append(p)
        return real(p)

    monkeypatch.setattr(models, "_sha256_file", counting)

    models.ensure_model(spec)
    assert calls == [path]  # marker is metadata, not an integrity boundary

    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    models.ensure_model(spec)
    assert len(calls) == 2  # mtime changed -> re-hashed
    assert json.loads(marker.read_text())["mtime_ns"] == path.stat().st_mtime_ns
    models.ensure_model(spec)
    assert len(calls) == 3  # marker does not suppress hashing

    marker.write_text("{not json")
    models.ensure_model(spec)
    assert len(calls) == 4  # broken marker -> still re-hashed

    marker.write_text(json.dumps({**json.loads(marker.read_text()), "sha256": "0" * 64}))
    models.ensure_model(spec)
    assert len(calls) == 5  # marker for another hash -> re-hashed
    assert server.count(spec) == 1


def test_valid_cache_without_marker(server: FakeServer) -> None:
    spec = server.spec(BODY)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(BODY)
    assert models.ensure_model(spec, offline=True) == path
    assert path.with_name(path.name + ".verified").exists()
    assert server.count(spec) == 0


# --------------------------------------------------------------------------- offline


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_offline_env(server: FakeServer, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    spec = server.spec(BODY)
    monkeypatch.setenv("PYMECARI_OFFLINE", value)
    with pytest.raises(ModelNotFoundError, match="offline"):
        models.ensure_model(spec)
    with pytest.raises(FileNotFoundError):
        models.download_model(spec)
    with pytest.raises(ModelDownloadError, match="offline"):
        models.download_model(spec, force=True)
    assert server.count(spec) == 0
    # Explicit offline=False overrides the environment.
    assert models.ensure_model(spec, offline=False).read_bytes() == BODY
    # Once cached, offline mode serves it.
    assert models.ensure_model(spec) == models.model_path(spec)
    assert server.count(spec) == 1


def test_offline_env_zero_means_online(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = server.spec(BODY)
    monkeypatch.setenv("PYMECARI_OFFLINE", "0")
    assert models.ensure_model(spec).read_bytes() == BODY


def test_offline_kwarg(server: FakeServer) -> None:
    spec = server.spec(BODY)
    with pytest.raises(ModelNotFoundError):
        models.ensure_model(spec, offline=True)
    assert server.count(spec) == 0


# --------------------------------------------------------------------------- locking


def test_lock_timeout(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "LOCK_TIMEOUT", 0.3)
    spec = server.spec(BODY)
    path = models.model_path(spec)
    lock = path.with_name(path.name + ".lock")
    with models._file_lock(lock, 1.0), pytest.raises(ModelDownloadError, match="lock"):
        models.ensure_model(spec)
    assert server.count(spec) == 0
    # Released: works now.
    assert models.ensure_model(spec).read_bytes() == BODY


def test_concurrent_downloads_multiprocessing(server: FakeServer) -> None:
    spec = server.spec(BODY, route=Route(BODY, delay=0.5))
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=models.ensure_model, args=(spec,)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    assert [p.exitcode for p in procs] == [0, 0, 0, 0]
    path = models.model_path(spec)
    assert path.read_bytes() == BODY
    assert server.count(spec) == 1
    assert _leftovers(path) == []


def test_concurrent_raw_downloads_multiprocessing(server: FakeServer) -> None:
    """The same lock contract applies to the current uncompressed release."""
    spec = _raw_spec(server, name="concurrent_raw")
    # Keep the fixture intentionally slow enough for spawned processes to
    # overlap while remaining small and deterministic.
    server.routes[f"/m/{spec.filename}"] = Route(RAW, delay=0.25)
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=models.ensure_model, args=(spec,)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    assert [p.exitcode for p in procs] == [0, 0, 0, 0]
    path = models.model_path(spec)
    assert path.read_bytes() == RAW
    assert server.count(spec) == 1
    assert _leftovers(path) == []


def _fields(spec: ModelSpec) -> dict[str, object]:
    return {f: getattr(spec, f) for f in ModelSpec.__dataclass_fields__}


# --------------------------------------------------------------------------- uncompressed cache


RAW = bytes(range(256)) * 400  # stands in for an uncompressed FlatBuffer


def _xz_spec(server: FakeServer, raw: bytes = RAW, *, bin_sha256: str | None = None) -> ModelSpec:
    import lzma

    body = lzma.compress(raw, check=lzma.CHECK_CRC64)
    spec = server.spec(body, "tinyxz")
    spec = ModelSpec(
        **{
            **_fields(spec),
            "bin_size": len(raw),
            "bin_sha256": bin_sha256 or hashlib.sha256(raw).hexdigest(),
        }
    )
    server.add(spec, Route(body))
    return spec


def _raw_spec(server: FakeServer, raw: bytes = RAW, name: str = "tinyraw") -> ModelSpec:
    """Create a release spec whose artifact is already an uncompressed .bin."""
    digest = hashlib.sha256(raw).hexdigest()
    spec = ModelSpec(
        name=name,
        filename=f"mecari_{name}.bin",
        sha256=digest,
        size=len(raw),
        url=f"{server.base_url}/m/mecari_{name}.bin",
        pron_type="prons",
        has_pitch_accent=True,
        bin_size=len(raw),
        bin_sha256=digest,
    )
    server.add(spec, Route(raw))
    return spec


def test_pinned_bin_hashes_for_release_models() -> None:
    for name in ("readings", "readings_pitch", "prons", "prons_pitch"):
        spec = models.MODELS[name]
        assert spec.bin_size is not None
        assert spec.bin_size == spec.size
        assert spec.bin_sha256 is not None
        assert len(spec.bin_sha256) == 64
    assert models.MODELS["tenji"].bin_size == models.MODELS["tenji"].size
    assert models.MODELS["tenji"].bin_sha256 == models.MODELS["tenji"].sha256
    assert models.bin_path("prons").name == "mecari_prons.bin"


def test_ensure_model_bin_creates_and_reuses(server: FakeServer) -> None:
    spec = _xz_spec(server)
    path = models.ensure_model_bin(spec)
    assert path is not None
    assert path == models.bin_path(spec)
    assert path.read_bytes() == RAW
    assert server.count(spec) == 1
    assert not list(path.parent.glob("*.tmp"))
    mtime = path.stat().st_mtime_ns
    assert models.ensure_model_bin(spec, offline=True) == path
    assert path.stat().st_mtime_ns == mtime  # not rewritten
    models.model_path(spec).unlink()  # the .bin alone is enough
    assert models.ensure_model_bin(spec, offline=True) == path


def test_ensure_model_bin_hash_mismatch_returns_none(server: FakeServer) -> None:
    spec = _xz_spec(server, bin_sha256="0" * 64)
    assert models.ensure_model_bin(spec) is None
    assert not models.bin_path(spec).exists()
    assert not list(models.bin_path(spec).parent.glob("*.tmp"))
    assert models.model_path(spec).is_file()  # the .bin.xz stays usable


def test_ensure_model_bin_without_pinned_hash(server: FakeServer) -> None:
    spec = server.spec(BODY, "nopin")
    assert models.ensure_model_bin(spec) is None
    assert server.count(spec) == 0


def test_ensure_model_bin_offline_missing_raises(server: FakeServer) -> None:
    spec = _xz_spec(server)
    with pytest.raises(ModelNotFoundError):
        models.ensure_model_bin(spec, offline=True)


def test_uncompressed_release_model_downloads_without_self_overwrite(server: FakeServer) -> None:
    spec = _raw_spec(server)
    path = models.ensure_model_bin(spec)
    assert path == models.model_path(spec) == models.bin_path(spec)
    assert path.read_bytes() == RAW
    assert spec.is_compressed is False
    assert server.count(spec) == 1
    assert not path.with_name(path.name + ".tmp").exists()
    # A verified raw artifact is reusable in offline mode and is not passed
    # through the XZ decompressor a second time.
    assert models.ensure_model_bin(spec, offline=True) == path
    assert server.count(spec) == 1


def test_uncompressed_release_model_rejects_corruption_offline(server: FakeServer) -> None:
    spec = _raw_spec(server)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x" * len(RAW))
    with pytest.raises(ModelIntegrityError, match="corrupted"):
        models.ensure_model_bin(spec, offline=True)
    assert server.count(spec) == 0


def test_uncompressed_release_model_redownloads_corruption(server: FakeServer) -> None:
    spec = _raw_spec(server)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x" * len(RAW))
    rebuilt = models.ensure_model_bin(spec)
    assert rebuilt is not None
    assert rebuilt.read_bytes() == RAW
    assert server.count(spec) == 1


def test_corrupted_uncompressed_sidecar_is_rebuilt(server: FakeServer) -> None:
    spec = _xz_spec(server)
    path = models.bin_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x" * len(RAW))
    rebuilt = models.ensure_model_bin(spec)
    assert rebuilt is not None
    assert rebuilt.read_bytes() == RAW
    assert server.count(spec) == 1


def test_truncated_xz_is_not_promoted_to_uncompressed_cache(server: FakeServer) -> None:
    """A verified but truncated XZ stream must leave no usable .bin behind."""
    import lzma

    raw = lzma.compress(RAW, check=lzma.CHECK_CRC64)
    spec = _xz_spec(server)
    truncated = raw[:-8]
    spec = ModelSpec(
        **{
            **_fields(spec),
            "sha256": hashlib.sha256(truncated).hexdigest(),
            "size": len(truncated),
            "bin_size": len(RAW),
            "bin_sha256": hashlib.sha256(RAW).hexdigest(),
        }
    )
    server.add(spec, Route(truncated))
    assert models.ensure_model_bin(spec) is None
    assert models.model_path(spec).is_file()
    assert not models.bin_path(spec).exists()
    assert not list(models.bin_path(spec).parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "alias", ["pron_aligner", "mecari_pron_aligner", "mecari_pron_aligner.bin"]
)
def test_resolve_aux_model(alias: str) -> None:
    spec = models.resolve_model(alias)
    assert spec is models.AUX_MODELS["pron_aligner"]
    assert spec.kind == "pron_aligner"
    assert spec.filename == "mecari_pron_aligner.bin"
    assert spec.size == 556696
    assert spec.url.endswith(f"/{models.MODEL_RELEASE}/mecari_pron_aligner.bin")
    assert all(s.kind == "analyzer" for s in models.MODELS.values())


def test_auxiliary_model_manifest_and_namespaced_cache(env: Path) -> None:
    foreign = models.resolve_model("foreign_to_kana")
    assert foreign.filename == "mecari_foreign_to_kana.bin"
    assert foreign.project == "google/mecari"
    assert foreign.release == models.MODEL_RELEASE
    assert foreign.bin_sha256 == foreign.sha256

    whitespace = models.resolve_model("tenji_whitespace")
    assert whitespace.filename == "ja_tenji_whitespace.bin"
    assert whitespace.project == "google/tenji"
    assert whitespace.release == "models-20261222"
    assert whitespace.cache_namespace == "google-tenji"
    assert models.model_path(whitespace) == (
        env / "models" / "google-tenji" / "models-20261222" / "ja_tenji_whitespace.bin"
    )


def test_analyzer_rejects_aux_model_before_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    import pymecari

    def no_download(*_a: object, **_k: object) -> None:
        raise AssertionError("must not fetch")

    monkeypatch.setattr(models, "ensure_model", no_download)
    with pytest.raises(ValueError, match="auxiliary model"):
        pymecari.Analyzer("pron_aligner")
