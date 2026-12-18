"""A stand-in analyzer for worker processes of ``preprocess --workers`` (spawn).

Monkeypatching ``cli.Analyzer`` does not reach spawned workers, so the unit tests
set ``pymecari._parallel._ANALYZER_FACTORY = "_parallel_fake:make"``; each worker
imports this module (``tests/unit`` is on the ``sys.path`` spawn passes on) and
uses :func:`make` instead of ``pymecari.Analyzer``.

Behaviour per text, controlled through environment variables (inherited by workers):

* ``BAD``: an analysis error.
* ``PYMECARI_FAKE_DELAY`` seconds of sleep per text (to interrupt a run).
* ``PYMECARI_FAKE_CRASH_AT``: the process exits with status 9 at this text.
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent


def _conftest() -> Any:
    spec = importlib.util.spec_from_file_location("_pymecari_unit_conftest", _HERE / "conftest.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make(model: str = "prons_pitch", **_: Any) -> Any:
    from pymecari import Analyzer
    from pymecari.errors import AnalysisError

    conf = _conftest()
    outputs = json.loads((_HERE / "data" / "native_outputs.json").read_text("utf-8"))
    split = json.loads((_HERE / "data" / "split_moras.json").read_text("utf-8"))
    delay_s = float(os.environ.get("PYMECARI_FAKE_DELAY", "0") or 0)
    crash_at = os.environ.get("PYMECARI_FAKE_CRASH_AT")

    def delay(text: str) -> None:
        if text == "BAD":
            raise AnalysisError("bad text", status=3)
        if crash_at is not None and text == crash_at:
            os._exit(9)
        if delay_s:
            time.sleep(delay_s)

    entry = outputs[model]
    engine = conf.FakeEngine(entry["info"], entry["results"], delay=delay)
    return Analyzer._from_engine(
        engine,
        name=model,
        split_moras=lambda pron: split.get(pron) or conf.simple_split_moras(pron),
    )
