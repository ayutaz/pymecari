"""The Tenji example keeps model-free and model-backed stages explicit."""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "tenji.py"


@dataclass(frozen=True)
class FakeResult:
    input: str
    output: str
    stage: str
    edits: tuple[dict[str, Any], ...] = ()
    supported_prefix_bytes: int | None = None
    diagnostics: str | None = None


@pytest.fixture
def example(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("tenji_example", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def test_model_free_kana_path_does_not_construct_converter(
    example: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(
        example.pymecari,
        "kana_to_tenji",
        lambda text: calls.append("kana") or FakeResult(text, "⠞", "kana_to_tenji"),
    )
    monkeypatch.setattr(
        example.pymecari,
        "tenji_to_hiragana",
        lambda text: calls.append("reverse") or FakeResult(text, "と", "tenji_to_hiragana"),
    )

    result = example.convert("と", kana_input=True)

    assert calls == ["kana", "reverse"]
    assert result["kana_to_tenji"]["output"] == "⠞"
    assert result["tenji_to_hiragana"]["output"] == "と"


def test_japanese_path_uses_context_manager_and_all_stages(
    example: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    class FakeConverter:
        def __init__(self, **kwargs: Any) -> None:
            events.append(f"init:{kwargs['offline']}")

        def __enter__(self) -> FakeConverter:
            events.append("enter")
            return self

        def __exit__(self, *exc: object) -> None:
            events.append("exit")

        def japanese_to_kana_for_tenji(self, text: str) -> FakeResult:
            return FakeResult(text, "と", "japanese_to_kana")

        def japanese_to_tenji(self, text: str) -> FakeResult:
            return FakeResult(text, "⠞", "japanese_to_tenji")

    monkeypatch.setattr(example.pymecari, "TenjiConverter", FakeConverter)
    monkeypatch.setattr(
        example.pymecari,
        "tenji_to_hiragana",
        lambda text: FakeResult(text, "と", "tenji_to_hiragana"),
    )

    result = example.convert("東京の23区", offline=True)

    assert events == ["init:True", "enter", "exit"]
    assert tuple(result) == ("japanese_to_kana", "japanese_to_tenji", "tenji_to_hiragana")
    assert result["japanese_to_tenji"]["output"] == "⠞"
