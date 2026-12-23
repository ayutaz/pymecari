"""Demo validation/model routing without installing the optional Gradio UI."""

from __future__ import annotations

import json
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import pymecari


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]) -> Any:
    events: list[dict[str, Any]] = []
    models: dict[str, Any] = {}

    class Widget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> Widget:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def click(self, *args: Any, **kwargs: Any) -> None:
            events.append(kwargs)

        submit = click

        def queue(self, **kwargs: Any) -> None:
            events.append(kwargs)

    ui = SimpleNamespace(
        **dict.fromkeys(
            [
                "Blocks",
                "Markdown",
                "Row",
                "Textbox",
                "Radio",
                "Button",
                "Dataframe",
                "JSON",
                "Examples",
            ],
            Widget,
        ),
        Error=ValueError,
    )
    monkeypatch.setitem(sys.modules, "gradio", ui)

    def shared(name: str) -> Any:
        if name not in models:
            models[name] = make_analyzer(
                "readings" if name.startswith("readings") else "prons_pitch"
            )
        return models[name]

    monkeypatch.setattr(pymecari, "get_shared_analyzer", shared)
    path = Path(__file__).resolve().parents[2] / "examples/spaces/app.py"
    namespace = runpy.run_path(str(path))
    return SimpleNamespace(**namespace, models=models, events=events)


@pytest.mark.parametrize("model", ["prons", "prons_pitch", "readings", "readings_pitch"])
def test_demo_multiple_sentences_models_json(demo: Any, model: str) -> None:
    reading, pron, accent, tokens, payload, elapsed = demo.analyze(
        "東京\n\n今日は良い天気です。", model
    )
    assert len(reading.splitlines()) == len(pron.splitlines()) == 2
    assert len(payload["results"]) == 2
    assert payload["model"] == model
    assert tokens
    assert elapsed
    assert all("path" not in row["model"] for row in payload["results"])
    json.dumps(payload, ensure_ascii=False)
    assert {row[0] for row in tokens} == {1, 2}
    assert len(demo.models) == 2
    if not model.endswith("_pitch"):
        assert "*_pitch" in accent


@pytest.mark.parametrize("text", ["x" * 1001, "x\n" * 17])
def test_oversized_demo_request_rejected_before_loading(demo: Any, text: str) -> None:
    with pytest.raises(ValueError, match=r"Use at most"):
        demo.analyze(text, "prons")
    assert demo.models == {}


def test_unknown_model_empty_input_and_accent_distinctions(demo: Any) -> None:
    with pytest.raises(ValueError, match="Unknown model"):
        demo.analyze("東京", "other")
    assert demo.analyze(" \n", "prons")[4]["results"] == []
    assert demo.models == {}
    assert demo._accent_mark(("あ", "め"), 0) == "あめ￣"
    assert demo._accent_mark(("あ", "め"), None) == "あめ？"
    assert demo._accent_mark(("あ", "め"), 1) == "あ＼め"


def test_both_submission_events_share_a_bounded_queue(demo: Any) -> None:
    assert demo.events[0]["concurrency_id"] == demo.events[1]["concurrency_id"] == "analysis"
    assert demo.events[0]["concurrency_limit"] == demo.events[1]["concurrency_limit"] == 1
    assert demo.events[2] == {"max_size": 16, "default_concurrency_limit": 1, "api_open": False}
