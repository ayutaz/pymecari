"""pymecari._with_shared retries when another thread closed the shared analyzer."""

from __future__ import annotations

from typing import Any

import pytest

import pymecari
from pymecari.errors import PymecariError


class _Fake:
    def __init__(self, closed: bool) -> None:
        self.closed = closed


def test_retries_while_closed_by_another_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[_Fake] = []

    def get(model: str) -> Any:
        a = _Fake(closed=len(made) < 10)  # the first 10 are closed before use
        made.append(a)
        return a

    def call(a: Any) -> str:
        if a.closed:
            raise PymecariError("the analyzer is closed")
        return "ok"

    monkeypatch.setattr(pymecari, "get_shared_analyzer", get)
    assert pymecari._with_shared("prons", call) == "ok"
    assert len(made) == 11


def test_other_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[_Fake] = []

    def get(model: str) -> Any:
        made.append(_Fake(closed=False))
        return made[-1]

    def call(a: Any) -> str:
        raise PymecariError("bad input")

    monkeypatch.setattr(pymecari, "get_shared_analyzer", get)
    with pytest.raises(PymecariError, match="bad input"):
        pymecari._with_shared("prons", call)
    assert len(made) == 1
