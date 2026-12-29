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


def test_converter_reuse_and_cleanup(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import compare_tenji
    import pytest

    from pymecari import _native

    factory = MagicMock()
    monkeypatch.setattr(_native, "NativeTenjiAdapter", factory)
    adapter = factory.return_value
    adapter.japanese_to_kana.side_effect = [{}, ValueError("failed")]
    model = tmp_path / "m.bin"
    model.write_bytes(b"test")
    args = argparse.Namespace(mecari_model=model, whitespace_model=model, aligner_model=None)

    def run_pair():
        with compare_tenji.binding("japanese_to_kana", args) as convert:
            convert("東京")
            convert("大阪")

    with pytest.raises(ValueError, match="failed"):
        run_pair()
    factory.assert_called_once()
    adapter.close.assert_called_once()
