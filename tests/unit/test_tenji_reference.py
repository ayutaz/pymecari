"""Explicit model selection must affect both sides of the Tenji comparison."""

import argparse
from pathlib import Path
from unittest.mock import MagicMock

import pymecari


def test_tenji_reference_analyzer_path(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import compare_tenji

    factory = MagicMock()
    monkeypatch.setattr(pymecari, "Analyzer", factory)
    monkeypatch.setattr(compare_tenji, "run_reference", lambda *_: [])
    model = tmp_path / "custom.bin"
    args = argparse.Namespace(mecari_model=model)
    compare_tenji.compare_stage("analyzer", Path("unused"), [], args)
    factory.assert_called_once_with("tenji", model_path=model, offline=True)
