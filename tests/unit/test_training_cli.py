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


def test_user_training_dictionary_is_validated_and_recorded(tmp_path, capsys):
    args = inputs(tmp_path)
    dictionary = tmp_path / "dictionary.tsv"
    dictionary.write_text("固有語\tこゆうご\n", encoding="utf8")
    assert cli.main([*args, "--check", "--user-dictionary", str(dictionary)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["user_dictionary_entries"] == 1
    assert report["user_dictionary_dev_matches"] == 0
    assert report["user_dictionary_holdout_matches"] == 0
    assert report["inputs"]["user_dictionary"] == _training._hash(dictionary)


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("固有語\tこゆうご\n固有語\tこゆうご\n", "duplicate surface"),
        ("固有語\tこゆうご\t1\n", "accent_type"),
        ("目下\tめした\n", "conflicts with approved"),
    ],
)
def test_user_training_dictionary_rejects_duplicates_accent_and_conflicts(
    tmp_path, contents, message, capsys
):
    args = inputs(tmp_path)
    dictionary = tmp_path / "dictionary.tsv"
    dictionary.write_text(contents, encoding="utf8")
    assert cli.main([*args, "--check", "--user-dictionary", str(dictionary)]) == 1
    assert message in capsys.readouterr().err


def test_user_training_dictionary_is_merged_deterministically(tmp_path):
    dictionary = tmp_path / "dictionary.tsv"
    dictionary.write_text("固有語\tこゆうご\n目下\tもっか\n", encoding="utf8")
    folder = tmp_path / "run"
    folder.mkdir()
    train = [_training._sample(sample())]
    extra = _training._load_user_training_dictionary(dictionary)
    _training._write_training_dictionary(folder, train, extra)
    assert (folder / "dictionary.ltsv").read_text(encoding="utf8") == (
        "surface:固有語\tpron:こゆうご\nsurface:目下\tpron:もっか\n"
    )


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

    changes = report["accent_changes"]["dev"]["quantization"]["all"]
    assert changes["changed_ids"]["availability"] == ["two"]
    assert changes["changed"]["nucleus_only"] == 0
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


def test_training_lineage_and_uptraining_options_are_recorded(tmp_path, capsys):
    args = inputs(tmp_path)
    for index in (2, 4):
        path = Path(args[index])
        value = json.loads(path.read_text(encoding="utf8"))
        value["accent_type"] = 0
        path.write_text(json.dumps(value), encoding="utf8")
    accent_train = tmp_path / "accent-train.mcorpus"
    accent_dev = tmp_path / "accent-dev.mcorpus"
    accent_train.write_text("accent\n", encoding="utf8")
    accent_dev.write_text("accent\n", encoding="utf8")
    base = tmp_path / "parent.bin"
    base.write_bytes(b"custom parent")
    assert (
        cli.main(
            [
                *args,
                "--check",
                "--initial-model",
                str(base),
                "--no-train-best-path",
                "--train-accent",
                "--accent-only-train",
                str(accent_train),
                "--accent-only-dev",
                str(accent_dev),
                "--allow-uptraining-alignment-failures",
                "--best-tolerant-epochs",
                "7",
                "--lattice-builder-threads",
                "4",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["lineage"] == {
        "parent_model_sha256": _training._hash(base),
        "parent_model_source": "custom",
        "training_kit_upstream": _training._UPSTREAM,
    }
    assert report["path_training"] is False
    assert report["best_tolerant_epochs"] == 7
    assert report["lattice_builder_threads"] == 4
    assert report["allow_uptraining_alignment_failures"] is True


def test_accent_only_requires_explicit_path_mode(tmp_path, capsys):
    args = inputs(tmp_path)
    assert cli.main([*args, "--check", "--no-train-best-path"]) == 1
    assert "requires --accent-only-train" in capsys.readouterr().err

    train_corpus = tmp_path / "accent-train.mcorpus"
    dev_corpus = tmp_path / "accent-dev.mcorpus"
    train_corpus.write_text("accent\n", encoding="utf8")
    dev_corpus.write_text("accent\n", encoding="utf8")
    assert (
        cli.main(
            [
                *args,
                "--check",
                "--train-accent",
                "--accent-only-train",
                str(train_corpus),
                "--accent-only-dev",
                str(dev_corpus),
            ]
        )
        == 1
    )
    assert "require --no-train-best-path" in capsys.readouterr().err


def test_fit_exposes_upstream_training_modes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    tools = tmp_path / "kit"
    (tools / "bin").mkdir(parents=True)
    (tools / "runfiles").mkdir()
    captured = []

    def run(command, **kwargs):
        captured.append(command)
        if len(captured) == 1:
            (tmp_path / "user.model").write_bytes(b"model")
        else:
            (tmp_path / "candidate.bin").write_bytes(b"fixed8")

    monkeypatch.setattr(_training.subprocess, "run", run)
    monkeypatch.setattr(_training, "_check_candidates", lambda *_: None)
    args = SimpleNamespace(
        model="prons_pitch",
        train_accent=True,
        train_best_path=False,
        accent_only_train=tmp_path / "accent-train.mcorpus",
        accent_only_dev=tmp_path / "accent-dev.mcorpus",
        arow_r=5.0,
        arow_c=0.0001,
        margin_bonus=0.25,
        epochs=3,
        best_tolerant_epochs=4,
        lattice_builder_threads=6,
        allow_uptraining_alignment_failures=True,
        train=tmp_path / "train.jsonl",
        dev=tmp_path / "dev.jsonl",
        _allow_accent=True,
    )
    args.accent_only_train.write_text("accent\n", encoding="utf8")
    args.accent_only_dev.write_text("accent\n", encoding="utf8")
    result = _training._fit(tmp_path, tools, tmp_path / "parent.bin", args)
    assert result == tmp_path / "candidate.bin"
    flags = set(captured[0])
    assert "--train_best_path=false" in flags
    assert "--ja_train_accent=true" in flags
    assert "--lattice_builder_threads=6" in flags
    assert "--best_tolerant_epochs=4" in flags
    assert "--allow_uptraining_alignment_failures=true" in flags
    assert any(flag.startswith("--accent_only_training_data=") for flag in flags)
