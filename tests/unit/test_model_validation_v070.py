"""Tests for the explicit v0.7 model validation preflight."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from pymecari import models
from pymecari.errors import ModelIntegrityError, ModelNotFoundError


def test_validate_model_checks_registered_digest_before_native(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "mecari_prons.bin"
    payload = b"not a model"
    path.write_bytes(payload)
    called = False

    def fail_if_called(*args: object, **kwargs: object) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr("pymecari._native.validate_model", fail_if_called)
    with pytest.raises(ModelIntegrityError, match=r"(size|SHA-256)"):
        models.validate_model(path)
    assert not called


def test_validate_model_returns_digest_and_native_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "custom-model.bin"
    payload = b"custom model bytes"
    path.write_bytes(payload)
    native = {"pron_type": "prons", "model_kind": "linear_pron_only"}
    monkeypatch.setattr("pymecari._native.validate_model", lambda data, **_: native)

    result = models.validate_model(path)
    assert result["path"] == str(path)
    assert result["size"] == len(payload)
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert result["expected_sha256"] is None
    assert result["source"] is None
    assert result["trusted"] is False
    assert result["native"] == native


def test_validate_model_does_not_download_missing_explicit_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "missing-model.bin"
    monkeypatch.setattr(
        "pymecari._native.validate_model",
        lambda *args, **kwargs: pytest.fail("native validation must not run"),
    )
    with pytest.raises(ModelNotFoundError):
        models.validate_model(path, offline=True)


def test_path_object_without_suffix_is_an_explicit_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ModelNotFoundError):
        models.validate_model(tmp_path / "prons_pitch", offline=True)


def test_custom_model_spec_is_not_marked_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "custom-model.bin"
    payload = b"custom model bytes"
    path.write_bytes(payload)
    spec = models.ModelSpec(
        name="custom",
        filename=path.name,
        sha256=hashlib.sha256(payload).hexdigest(),
        size=len(payload),
        url="https://untrusted.example/model.bin",
        pron_type="prons",
        has_pitch_accent=False,
    )
    monkeypatch.setattr(models, "ensure_model", lambda *_args, **_kwargs: path)
    monkeypatch.setattr(
        "pymecari._native.validate_model",
        lambda data, **_: {"model_kind": "custom"},
    )
    result = models.validate_model(spec, offline=True)
    assert result["trusted"] is False
    assert result["source"] is None
    assert result["expected_sha256"] is None


def test_validate_model_bounds_python_read_before_native(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "large-model.bin"
    path.write_bytes(b"0123456789")
    monkeypatch.setattr(
        "pymecari._native.validate_model",
        lambda *args, **kwargs: pytest.fail("native validation must not run"),
    )
    with pytest.raises(ModelIntegrityError, match="validation limit"):
        models.validate_model(path, max_model_bytes=4)


@pytest.mark.parametrize("value", [-1, 2**64, True, 1.5])
def test_invalid_limit_precedes_lookup(value):
    with pytest.raises((TypeError, ValueError), match="max_decompressed_bytes"):
        models.validate_model("prons", max_decompressed_bytes=value, offline=True)


def test_auxiliary_model_is_rejected_before_lookup():
    with pytest.raises(ValueError, match="analyzer model"):
        models.validate_model("pron_aligner", offline=True)
