from __future__ import annotations

import json
import os
from argparse import Namespace
from pathlib import Path

import pytest
from benchmarks import bench_serial_kana as bench


def test_digest_preserves_boundaries() -> None:
    assert bench.digest(["日本", "語"]) != bench.digest(["日", "本語"])
    assert bench.digest(["日", "本"]) != bench.digest(["日\n本"])
    assert bench.digest([""]) != bench.digest([])


@pytest.mark.parametrize("text", ["", "　", "東京\n\n大阪", "東京\n東京", "準備"])
def test_reject_bad_inputs(tmp_path: Path, text: str) -> None:
    warm = tmp_path / "warm"
    warm.write_text("準備", encoding="utf-8")
    corpus = tmp_path / "test"
    corpus.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=r"nonblank|Duplicate"):
        bench.inputs(warm, corpus)


@pytest.mark.parametrize("field", ["input", "warmup", "model", "output"])
def test_reject_drift(field: str) -> None:
    row = dict.fromkeys(("input", "warmup", "model", "output"), "same")
    with pytest.raises(ValueError, match=field):
        bench.check(row, {**row, field: "changed"})


def test_fresh_process_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    args = Namespace(reference="old", candidate="new", warmup="warm", input="test", cpu=1, repeat=2)
    monkeypatch.setenv("PYMECARI_NATIVE_LIB", "wrong")

    def worker(cmd, *, env, timeout):
        assert cmd[1] == "-I"
        assert timeout > 0
        assert env["PYMECARI_OFFLINE"] == "1"
        assert "PYMECARI_NATIVE_LIB" not in env
        name = cmd[cmd.index("--worker") + 1]
        calls.append(name)
        return json.dumps(
            dict(input="a", warmup="b", model="c", output="d", native=name, sentences_per_s=1)
        )

    monkeypatch.setattr(bench.platform, "platform", lambda: "test")
    monkeypatch.setattr(bench.subprocess, "check_output", worker)
    report = bench.compare(args)
    assert calls == ["old", "new", "new", "old", "new", "old", "old", "new"]
    assert len(report["sets"]) == 2
    assert os.environ["PYMECARI_NATIVE_LIB"] == "wrong"
