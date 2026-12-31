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
        {"text": "目下#の人"},
        {"text": "目下(の)人"},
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
    (tmp_path / "tools.json").write_text(json.dumps({"upstream": _training._UPSTREAM}))
    with pytest.raises(ValueError, match="format"):
        _training._tools(tmp_path)


def test_report_separates_quantization_and_does_not_include_sentences(tmp_path, monkeypatch):
    from types import SimpleNamespace

    args = inputs(tmp_path)
    dest = tmp_path / "run"
    base = tmp_path / "base.bin"
    base.write_bytes(b"base")
    monkeypatch.setattr(_training, "_tools", lambda _: {})
    monkeypatch.setattr(
        _training.models,
        "resolve_model",
        lambda _: SimpleNamespace(bin_sha256=_training._hash(base)),
    )

    class Fake:
        def __init__(self, model, model_path=None, **kwargs):
            self.model_info = SimpleNamespace(path=model_path or base)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def analyze(self, text):
            pron = "before" if self.model_info.path == base else "after"
            accent = 0 if self.model_info.path.name == "user.model" else None
            phrase = SimpleNamespace(start=0, end=2, pron=pron, accent_type=accent)
            return SimpleNamespace(pron=pron, tokens=[phrase], accent_phrases=[phrase])

    def fit(folder, *_):
        (folder / "user.model").write_bytes(b"float")
        candidate = folder / "candidate.bin"
        candidate.write_bytes(b"quantized")
        return candidate

    monkeypatch.setattr(_training, "_fit", fit)
    monkeypatch.setattr(_training, "Analyzer", Fake)
    assert cli.main([*args, "--tools", str(tmp_path), "--output", str(dest)]) == 0
    report = json.loads((dest / "report.json").read_bytes())
    assert report["changed_ids"] == ["two"]
    assert report["quantization_changed_ids"] == []
    assert report["quantization_phrase_changed_ids"] == ["two"]
    assert "目下" not in json.dumps(report, ensure_ascii=False)
    assert sorted(p.name for p in dest.iterdir()) == ["candidate.bin", "report.json"]


def test_incomplete_publication_leaves_no_report(tmp_path):
    dest = tmp_path / "output"
    dest.mkdir()
    with pytest.raises(FileNotFoundError):
        _training._publish(tmp_path, dest, tmp_path / "missing.bin", {})
    assert not list(dest.iterdir())


def test_optional_raw_model_rollback(tmp_path):
    dest = tmp_path / "output"
    dest.mkdir()
    (tmp_path / "user.model").write_bytes(b"raw")
    summary = {"keep_unquantized": True}
    with pytest.raises(FileNotFoundError):
        _training._publish(tmp_path, dest, tmp_path / "missing.bin", summary)
    assert not list(dest.iterdir())
    fixed = tmp_path / "fixed"
    fixed.write_bytes(b"fixed")
    _training._publish(tmp_path, dest, fixed, summary)
    assert (dest / "unquantized.bin").read_bytes() == b"raw"
    assert (dest / "candidate.bin").read_bytes() == b"fixed"


def test_missing_candidate_identifies_split_and_line(tmp_path):
    from types import SimpleNamespace

    args = inputs(tmp_path)
    files = SimpleNamespace(train=Path(args[2]), dev=Path(args[4]))
    (tmp_path / "user_train.unknown_tokens").write_bytes(b"")
    unknown = tmp_path / "user_test.unknown_tokens"
    unknown.write_text("surface:目下\tpron:めした\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"dev\.jsonl:1: missing candidate"):
        _training._check_candidates(tmp_path, files)
    unknown.write_bytes(b"")
    _training._check_candidates(tmp_path, files)


@pytest.mark.parametrize("arg", ["--arow-r", "--arow-c", "--margin-bonus"])
@pytest.mark.parametrize("value", ["0", "nan", "inf", "-1", "1e100"])
def test_bad_parameter(arg, value, tmp_path, capsys):
    assert cli.main([*inputs(tmp_path), "--check", arg, value]) == 1
    assert arg in capsys.readouterr().err


def test_optimizer_report(tmp_path, capsys):
    assert cli.main([*inputs(tmp_path), "--check", "--arow-r", "50"]) == 0
    options = json.loads(capsys.readouterr().out)["optimizer"]
    assert options == {"arow_r": 50, "arow_c": 0.0001, "margin_bonus": 0.25}
