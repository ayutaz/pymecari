"""The training command must remain optional and preserve existing files."""

import json
from pathlib import Path

import pytest

from pymecari import _training, cli


def sample(**overrides):
    return {
        "id": "one",
        "text": "目下の課題",
        "start": 0,
        "end": 2,
        "surface": "目下",
        "pron": "もっか",
        "approved": True,
        "reason": "review",
        **overrides,
    }


def inputs(tmp_path):
    items = [sample(), sample(id="two", text="目下の人", pron="めした")]
    args = ["train"]
    for name, record in zip(("train", "dev"), items, strict=True):
        path = tmp_path / (name + ".jsonl")
        path.write_text(json.dumps(record), encoding="utf8")
        args.extend(["--" + name, str(path)])
    return args


def test_validate_no_tools_or_models(tmp_path, capsys):
    args = inputs(tmp_path)
    assert cli.main([*args, "--check"]) == 0
    assert json.loads(capsys.readouterr().out)["train"] == 1
    assert cli.main([*args, "--check", "--holdout", args[-1]]) == 1
    assert "dev.jsonl:1" in capsys.readouterr().err
    assert cli.main([*args, "--check", "--epochs", "0"]) == 1
    assert cli.main(args) == 1
    assert _training._sample(sample()).markup() == "[目下]{もっか}の課題"


@pytest.mark.parametrize(
    "changes",
    [
        {"approved": 1},
        {"start": False},
        {"pron": "モッカ"},
        {"surface": "今日"},
        {"text": "目下[の]人"},
        {"text": "目下\n注釈"},
        {"reason": ""},
        {"accent_type": 0},
        {"start": -1},
        {"end": 0},
        {"end": 3},
        {"pron": "もっか\t"},
    ],
)
def test_invalid_records(tmp_path, changes, capsys):
    args = inputs(tmp_path)
    Path(args[2]).write_text(json.dumps(sample(**changes)), encoding="utf8")
    assert cli.main([*args, "--check"]) == 1
    assert "train.jsonl:1" in capsys.readouterr().err


def test_no_overwrite_or_partial(tmp_path, monkeypatch):
    args = inputs(tmp_path)
    dest = tmp_path / "existing"
    dest.mkdir()
    old = dest / "candidate.bin"
    old.write_bytes(b"original")
    monkeypatch.setattr(_training, "_tools", lambda _: {})
    assert cli.main([*args, "--tools", str(tmp_path), "--output", str(dest)]) == 1
    assert old.read_bytes() == b"original"

    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(_training, "Analyzer", interrupt)
    new = tmp_path / "new"
    assert cli.main([*args, "--tools", str(tmp_path), "--output", str(new)]) == 130
    assert not new.exists()


def test_invalid_kit(tmp_path, monkeypatch):
    monkeypatch.setattr(_training.platform, "system", lambda: "Linux")
    monkeypatch.setattr(_training.platform, "machine", lambda: "x86_64")
    (tmp_path / "tools.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="revision"):
        _training._tools(tmp_path)
