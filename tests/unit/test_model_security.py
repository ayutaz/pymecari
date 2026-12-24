"""Security regression tests for model cache and download boundaries."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from pymecari import models
from pymecari.errors import ModelDownloadError
from pymecari.models import ModelSpec


def _spec(body: bytes, *, url: str = "file:///model.bin.xz") -> ModelSpec:
    return ModelSpec(
        name="security-test",
        filename="mecari_security-test.bin.xz",
        sha256=hashlib.sha256(body).hexdigest(),
        size=len(body),
        url=url,
        pron_type="prons",
        has_pitch_accent=False,
    )


def test_same_size_replacement_with_preserved_mtime_is_rehashed(tmp_path: Path) -> None:
    good = b"A" * 64
    bad = b"B" * 64
    path = tmp_path / "model.bin.xz"
    spec = _spec(good)
    path.write_bytes(good)
    models._write_marker(path, spec)
    before = path.stat()

    path.write_bytes(bad)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

    # A marker is metadata, not an integrity boundary.  The model must be
    # hashed before ensure_model can hand it to the native loader.
    assert models._is_valid_cached(path, spec) is False
    assert models._is_valid_cached(path, spec, use_marker=True) is False


def test_https_redirect_to_http_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = b"model-bytes"
    spec = _spec(body, url="https://example.invalid/model.bin.xz")

    class Response:
        headers: ClassVar[dict[str, str]] = {"Content-Length": str(len(body))}

        def geturl(self) -> str:
            return "http://mirror.invalid/model.bin.xz"

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self, _size: int) -> bytes:
            return body

    monkeypatch.setattr(models.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    with pytest.raises(ModelDownloadError, match="HTTPS model download"):
        models._fetch_once(
            spec.url,
            tmp_path / "model.part",
            spec,
            models._Progress(False, spec.filename, spec.size),
        )


def test_explicit_http_mirror_remains_allowed() -> None:
    response = SimpleNamespace(geturl=lambda: "http://mirror.invalid/model.bin.xz")
    models._check_final_url("http://mirror.invalid/model.bin.xz", response)
