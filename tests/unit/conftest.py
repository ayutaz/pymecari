"""Fixtures for unit tests (no native library, no model files needed).

``data/native_outputs.json`` holds real ``mecari_engine_analyze_json`` /
``mecari_engine_info_json`` outputs captured from the native library, and
``data/split_moras.json`` the matching ``mecari_split_moras_json`` outputs.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

DATA_DIR = Path(__file__).resolve().parent / "data"

_SMALL = frozenset("ぁぃぅぇぉゃゅょゎゕゖァィゥェォャュョヮヵヶ")


def simple_split_moras(pron: str) -> list[str]:
    """Pure-Python stand-in for the native mora splitter (small kana attach)."""
    out: list[str] = []
    for ch in pron:
        if ch in _SMALL and out:
            out[-1] += ch
        else:
            out.append(ch)
    return out


class FakeEngine:
    """Stands in for ``pymecari._native.NativeEngine``.

    Returns canned JSON for known texts; for other texts it returns one token
    per character (pron = the character) so arbitrary inputs work.
    """

    def __init__(
        self,
        info: dict[str, Any],
        results: dict[str, dict[str, Any]],
        *,
        delay: Callable[[str], None] | None = None,
    ) -> None:
        self._info = info
        self._results = results
        self._delay = delay
        self.closed = False
        self.calls: list[str] = []
        self.threads: set[int] = set()
        self._lock = threading.Lock()

    def info(self) -> dict[str, Any]:
        return dict(self._info)

    def analyze(self, text: str) -> dict[str, Any]:
        if self.closed:
            raise RuntimeError("fake engine closed")
        with self._lock:
            self.calls.append(text)
            self.threads.add(threading.get_ident())
        if self._delay is not None:
            self._delay(text)
        if text in self._results:
            return json.loads(json.dumps(self._results[text]))
        return _synthetic(text, bool(self._info.get("has_pitch_accent")))

    def close(self) -> None:
        self.closed = True


def _synthetic(text: str, pitch: bool) -> dict[str, Any]:
    tokens = []
    offset = 0
    for i, ch in enumerate(text):
        n = len(ch.encode("utf-8"))
        if not ch.isspace():
            tokens.append(
                {
                    "surface": ch,
                    "normalized_surface": ch,
                    "leading_whitespace": "",
                    "orig_byte_begin": offset,
                    "orig_byte_end": offset + n,
                    "norm_byte_begin": offset,
                    "norm_byte_end": offset + n,
                    "is_semiotic": False,
                    "semiotic_type": None,
                    "pron_parts": [
                        {
                            "pron": ch,
                            "is_special": False,
                            "is_foreign_script": False,
                            "has_accent": pitch,
                            "phrase_start": pitch and i == 0,
                            "accent_type": 0,
                        }
                    ],
                }
            )
        offset += n
    return {
        "normalized_text": text,
        "has_normalization_changes": False,
        "has_pitch_accent": pitch,
        "trailing_whitespace": "",
        "tokens": tokens,
    }


@pytest.fixture(scope="session")
def native_outputs() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DATA_DIR / "native_outputs.json").read_text("utf-8"))
    return data


@pytest.fixture(scope="session")
def split_moras() -> Callable[[str], Sequence[str]]:
    table: dict[str, list[str]] = json.loads((DATA_DIR / "split_moras.json").read_text("utf-8"))

    def split(pron: str) -> Sequence[str]:
        return table.get(pron) or simple_split_moras(pron)

    return split


@pytest.fixture
def make_engine(native_outputs: dict[str, Any]) -> Callable[..., FakeEngine]:
    def make(model: str = "prons_pitch", **kwargs: Any) -> FakeEngine:
        entry = native_outputs[model]
        return FakeEngine(entry["info"], entry["results"], **kwargs)

    return make


@pytest.fixture
def make_analyzer(
    make_engine: Callable[..., FakeEngine],
    split_moras: Callable[[str], Sequence[str]],
) -> Callable[..., Any]:
    from pymecari import Analyzer

    def make(model: str = "prons_pitch", **kwargs: Any) -> Any:
        engine = make_engine(model, **kwargs)
        analyzer = Analyzer._from_engine(engine, name=model, split_moras=split_moras)
        analyzer.fake_engine = engine  # type: ignore[attr-defined]
        return analyzer

    return make
