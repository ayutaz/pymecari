"""Unit tests for the Python-side Tenji edit contract."""

from __future__ import annotations

from pathlib import Path

import pytest

from pymecari import tenji
from pymecari.errors import (
    AnalysisError,
    ModelNotFoundError,
    NativeLibraryError,
    PymecariError,
)


def _edits(source: str, output: str, *, changed: bool = True) -> list[dict[str, object]]:
    return [
        {
            "has_change": changed,
            "source_index": 0,
            "old_length": len(source.encode()),
            "destination_index": 0,
            "new_length": len(output.encode()),
        }
    ]


def test_parse_edits_retains_utf8_and_codepoint_coordinates() -> None:
    result = tenji._coerce_conversion(
        {"output": "⠞", "edits": _edits("東", "⠞")}, "東", "kana_to_tenji"
    )
    span = result.edits[0]
    assert span.source_byte_start == 0
    assert span.source_byte_end == len("東".encode()) == 3
    assert span.source_codepoint_start == 0
    assert span.source_codepoint_end == 1
    assert span.destination_byte_end == len("⠞".encode()) == 3
    assert span.destination_codepoint_end == 1
    assert span.source_start == 0
    assert span.destination_end == 1
    assert span.changed is True


def test_parse_edits_allows_many_to_many_and_unchanged_spans() -> None:
    source = "東京"
    output = "とーきょー"
    records = [
        {
            "has_change": True,
            "source_index": 0,
            "old_length": len(source.encode()),
            "destination_index": 0,
            "new_length": len(output.encode()),
        }
    ]
    result = tenji._coerce_conversion(
        {"output": output, "edits": records}, source, "japanese_to_kana"
    )
    assert result.edits[0].source_length == 2
    assert result.edits[0].destination_length == 5

    source = "あい"
    output = "あい"
    result = tenji._coerce_conversion(
        {"output": output, "edits": _edits(source, output, changed=False)}, source, "kana_to_tenji"
    )
    assert result.edits[0].changed is False


def test_parse_edits_requires_complete_contiguous_stream() -> None:
    with pytest.raises(AnalysisError, match="contiguous"):
        tenji._coerce_conversion(
            {
                "output": "あい",
                "edits": [
                    {
                        "has_change": False,
                        "source_index": len("あ".encode()),
                        "old_length": len("い".encode()),
                        "destination_index": 0,
                        "new_length": len("い".encode()),
                    }
                ],
            },
            "あい",
            "kana_to_tenji",
        )
    with pytest.raises(AnalysisError, match="complete"):
        tenji._coerce_conversion(
            {"output": "あい", "edits": _edits("あ", "あ", changed=False)},
            "あい",
            "kana_to_tenji",
        )


def test_parse_edits_rejects_non_boundary_offsets() -> None:
    with pytest.raises(AnalysisError, match="UTF-8 code point"):
        tenji._coerce_conversion(
            {
                "output": "あ",
                "edits": [
                    {
                        "has_change": False,
                        "source_index": 0,
                        "old_length": 1,
                        "destination_index": 0,
                        "new_length": len("あ".encode()),
                    }
                ],
            },
            "あ",
            "kana_to_tenji",
        )


def test_model_free_functions_load_native_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class FakeNative:
        @staticmethod
        def kana_to_tenji(text: str) -> dict[str, object]:
            calls.append(text)
            return {
                "output": "⠞",
                "edits": _edits(text, "⠞"),
                "supported_prefix_bytes": len(text.encode()),
            }

    monkeypatch.setattr(tenji, "_native_module", FakeNative)
    result = tenji.kana_to_tenji("と")
    assert result.output == "⠞"
    assert result.supported_prefix_bytes == len("と".encode())
    assert calls == ["と"]


def test_model_free_functions_report_missing_capability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tenji, "_native_module", object)
    with pytest.raises(NativeLibraryError, match="Tenji conversion"):
        tenji.tenji_to_hiragana("⠞")


def test_tenji_converter_closes_native_handle_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeAdapter:
        closed = False

        def japanese_to_tenji(self, text: str) -> dict[str, object]:
            return {"output": "⠞", "edits": _edits(text, "⠞")}

        def close(self) -> None:
            self.closed = True

    adapter = FakeAdapter()
    mecari = tmp_path / "mecari.bin"
    whitespace = tmp_path / "whitespace.bin"
    mecari.write_bytes(b"mecari")
    whitespace.write_bytes(b"whitespace")

    def make_adapter(*_args: object, **_kwargs: object) -> FakeAdapter:
        return adapter

    monkeypatch.setattr(tenji._native, "NativeTenjiAdapter", make_adapter)
    converter = tenji.TenjiConverter(mecari_model_path=mecari, whitespace_model_path=whitespace)
    assert converter.japanese_to_tenji("と").output == "⠞"
    converter.close()
    converter.close()
    assert converter.closed
    assert adapter.closed
    with pytest.raises(PymecariError, match="closed"):
        converter.japanese_to_tenji("と")


def test_tenji_converter_resolves_named_models_and_optional_aligner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model_paths = {
        "tenji": tmp_path / "mecari_tenji.bin",
        "tenji_whitespace": tmp_path / "ja_tenji_whitespace.bin",
        "pron_aligner": tmp_path / "mecari_pron_aligner.bin",
    }
    for path in model_paths.values():
        path.write_bytes(path.name.encode())
    requested: list[str] = []

    def ensure_model(name: str, *, offline: bool | None) -> Path:
        requested.append(name)
        return model_paths[name]

    class FakeAdapter:
        def __init__(self, *buffers: bytes, **kwargs: object) -> None:
            self.buffers = buffers
            self.kwargs = kwargs

        def close(self) -> None:
            return None

    monkeypatch.setattr(tenji.models, "ensure_model", ensure_model)
    monkeypatch.setattr(tenji._native, "NativeTenjiAdapter", FakeAdapter)
    converter = tenji.TenjiConverter(offline=True, use_pron_aligner=True)
    assert requested == ["tenji", "tenji_whitespace", "pron_aligner"]
    assert converter._native.buffers == tuple(path.read_bytes() for path in model_paths.values())
    converter.close()


def test_tenji_converter_model_paths_skip_model_resolver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mecari = tmp_path / "mecari.bin"
    whitespace = tmp_path / "whitespace.bin"
    mecari.write_bytes(b"mecari")
    whitespace.write_bytes(b"whitespace")
    monkeypatch.setattr(
        tenji.models,
        "ensure_model",
        lambda *_args, **_kwargs: pytest.fail("named resolver must not run for explicit paths"),
    )

    class FakeAdapter:
        def __init__(self, *buffers: bytes, **_kwargs: object) -> None:
            self.buffers = buffers

        def close(self) -> None:
            return None

    monkeypatch.setattr(tenji._native, "NativeTenjiAdapter", FakeAdapter)
    converter = tenji.TenjiConverter(mecari_model_path=mecari, whitespace_model_path=whitespace)
    assert converter._native.buffers == (b"mecari", b"whitespace", None)
    converter.close()


def test_tenji_converter_rejects_model_over_memory_budget(tmp_path: Path) -> None:
    mecari = tmp_path / "mecari.bin"
    whitespace = tmp_path / "whitespace.bin"
    mecari.write_bytes(b"123456789")
    whitespace.write_bytes(b"ok")
    with pytest.raises(ModelNotFoundError, match="memory budget"):
        tenji.TenjiConverter(
            mecari_model_path=mecari,
            whitespace_model_path=whitespace,
            max_decompressed_bytes=8,
        )


def test_conversion_requires_edit_records() -> None:
    with pytest.raises(AnalysisError, match="edit spans"):
        tenji._coerce_conversion({"output": "⠞"}, "と", "kana_to_tenji")


@pytest.mark.parametrize("bad", [None, 1, b"to"])
def test_input_must_be_unicode_string(bad: object) -> None:
    with pytest.raises(TypeError, match="must be str"):
        tenji._validate_text(bad, "text")
