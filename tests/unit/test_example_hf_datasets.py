"""``examples/hf_datasets.py`` map functions (fake engine; ``datasets`` not needed)."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import pymecari

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "hf_datasets.py"
TEXTS = ["吾輩は猫である。", "", "橋の端で箸を使う。"]


@pytest.fixture
def example(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> tuple[ModuleType, list[Any]]:
    """The example module with ``pymecari.Analyzer`` faked; returns (module, analyzers made)."""
    made: list[Any] = []

    def factory(model: str = "prons_pitch", **_: Any) -> Any:
        analyzer = make_analyzer(model)
        made.append(analyzer)
        return analyzer

    monkeypatch.setattr(pymecari, "Analyzer", factory)
    spec = importlib.util.spec_from_file_location("hf_datasets_example", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module, made


def test_add_readings_and_add_pron(example: tuple[ModuleType, list[Any]]) -> None:
    module, made = example
    full = module.add_readings({"text": TEXTS}, num_threads=1, tag="x")
    assert set(full) == {"pron", "accent_prons", "accent_types", "phonemes"}
    assert all(len(v) == len(TEXTS) for v in full.values())
    reference = made[0]
    assert full["pron"] == [reference.reading(t) for t in TEXTS]
    assert full["accent_prons"] == [
        [p.pron for p in reference.analyze(t).accent_phrases] for t in TEXTS
    ]
    pron = module.add_pron({"text": TEXTS}, num_threads=2)
    assert pron == {"pron": full["pron"]}
    assert len(made) == 1  # one analyzer per process, reused


def test_one_analyzer_per_process(
    example: tuple[ModuleType, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    module, made = example
    first = module.analyzer()
    assert module.analyzer() is first
    monkeypatch.setattr(module.os, "getpid", lambda: -1)  # as in a forked map worker
    second = module.analyzer()
    assert second is not first
    assert not first.closed  # the parent's analyzer is left alone
    assert made == [first, second]


def test_cache_tag_names_version_and_model(example: tuple[ModuleType, list[Any]]) -> None:
    module, _ = example
    tag = module.cache_tag()
    assert pymecari.__version__ in tag
    assert pymecari.models.resolve_model(module.MODEL).sha256 in tag


def test_map_with_datasets(example: tuple[ModuleType, list[Any]]) -> None:
    datasets = pytest.importorskip("datasets")
    module, _ = example
    ds = datasets.Dataset.from_dict({"text": TEXTS})
    out = ds.map(module.add_pron, batched=True, batch_size=2, fn_kwargs={"tag": "x"})
    assert out["text"] == TEXTS
    assert out["pron"] == module.add_pron({"text": TEXTS})["pron"]
