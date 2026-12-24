from __future__ import annotations

from pathlib import Path

import pytest

from pymecari import ForeignToKanaConverter
from pymecari import foreign as foreign_mod
from pymecari.errors import ModelNotFoundError, PymecariError


class FakeNative:
    closed = False

    def __init__(self, data: bytes, *, max_decompressed_bytes: int) -> None:
        assert data == b"model"
        assert max_decompressed_bytes == 128

    def convert(self, text: str) -> list[dict[str, str | None]]:
        return [{"surface": word, "pron": None if word == "?" else "かな"} for word in text.split()]

    def close(self) -> None:
        self.closed = True


def test_standalone_converter_preserves_word_order_and_null(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model = tmp_path / "model.bin"
    model.write_bytes(b"model")
    monkeypatch.setattr(foreign_mod._native, "NativeForeignToKanaAdapter", FakeNative)
    converter = ForeignToKanaConverter(model, max_decompressed_bytes=128)
    assert converter.convert("emperor ? world") == [
        ("emperor", "かな"),
        ("?", None),
        ("world", "かな"),
    ]
    assert converter.convert_batch(["one", "two three"]) == [
        [("one", "かな")],
        [("two", "かな"), ("three", "かな")],
    ]
    converter.close()
    assert converter.closed
    with pytest.raises(PymecariError, match="closed"):
        converter.convert("x")


def test_missing_model_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ModelNotFoundError, match="model file not found"):
        ForeignToKanaConverter(tmp_path / "missing.bin")


def test_invalid_max_bytes_and_model_type_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(foreign_mod.models, "ensure_model", lambda *args, **kwargs: Path("unused"))
    with pytest.raises(ValueError, match="max_decompressed_bytes"):
        ForeignToKanaConverter(max_decompressed_bytes=-1)
    with pytest.raises(ValueError, match="max_decompressed_bytes"):
        foreign_mod._native.NativeForeignToKanaAdapter(b"x", max_decompressed_bytes=True)
    with pytest.raises(TypeError, match="model must be bytes"):
        foreign_mod._native.NativeForeignToKanaAdapter("x")  # type: ignore[arg-type]


def test_native_foreign_adapter_rejects_surrogate_and_process_inheritance() -> None:
    from pymecari import _native

    adapter = _native.NativeForeignToKanaAdapter.__new__(_native.NativeForeignToKanaAdapter)
    adapter._owner_pid = 1  # guaranteed different from the current process
    adapter._closed = False
    adapter._handle = 1
    adapter._inflight = 0
    adapter._lock = __import__("threading").Lock()
    with pytest.raises(PymecariError, match="process boundary"):
        adapter.convert("x")
    assert adapter.closed
