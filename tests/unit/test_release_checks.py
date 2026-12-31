"""Offline checks, dictionary changes, training spans and per-line regressions."""

import json
from dataclasses import replace

import pytest
from scripts.ci import domain_quality

from pymecari import _native, _training, cli, models, training
from pymecari._context import ContextDictionary, ContextRule
from pymecari._review_page import PAGE
from pymecari.errors import NativeLibraryError


def test_offline_cannot_be_cleared(tmp_path, monkeypatch, capsys):
    config = tmp_path / "settings.json"
    for flag, env, default in [
        (True, "0", False),
        (False, "1", False),
        (False, "0", True),
        (False, "0", False),
    ]:
        monkeypatch.setenv("PYMECARI_OFFLINE", env)
        config.write_text(json.dumps({"offline": default}), encoding="utf8")
        args = cli.build_parser().parse_args(
            ["analyze", "--config", str(config), *(["--offline"] if flag else []), "test"]
        )
        assert cli._configure(args)
        assert models._offline(args.offline) == (flag or env == "1" or default)
    config.write_text('{"offline":0}', encoding="utf8")
    assert cli.main(["analyze", "--config", str(config), "test"]) == 2
    assert "hint:" in capsys.readouterr().err


def test_inspection_no_mutation(tmp_path, monkeypatch, capsys):
    cache = tmp_path / "cache"
    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(cache))
    monkeypatch.setattr(models, "ensure_model", lambda *a, **kw: pytest.fail("unexpected download"))
    assert cli.main(["cache", "inspect"]) == 0
    capsys.readouterr()
    assert cli.main(["cache", "inspect", "prons_pitch"]) == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["prons_pitch"]["state"] == "missing"
    assert "pymecari download prons_pitch" in out.err

    def unavailable():
        raise NativeLibraryError("no library")

    monkeypatch.setattr(_native, "build_info", unavailable)
    assert cli.main(["doctor", "-m", "prons_pitch", "-m", "unknown"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["ok"]
    assert report["native"]["hint"]
    assert report["models"]["unknown"]["state"] == "error"
    assert report["models"]["prons_pitch"]["state"] == "missing"
    assert not cache.exists()


def test_doctor_verified(tmp_path, monkeypatch, capsys):
    import hashlib

    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(_native, "build_info", lambda: {})
    monkeypatch.setattr(_native, "abi_version", lambda: 1)
    monkeypatch.setattr(_native, "abi_minor_version", lambda: 10)
    spec = replace(
        models.resolve_model("prons_pitch"), size=1, sha256=hashlib.sha256(b"a").hexdigest()
    )
    monkeypatch.setitem(models.MODELS, spec.name, spec)
    path = models.model_path(spec)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"a")
    assert cli.main(["doctor"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    path.write_bytes(b"b")
    assert cli.main(["doctor"]) == 1
    assert json.loads(capsys.readouterr().out)["models"][spec.name]["state"] == "invalid"


def test_inspect_before_application(tmp_path, capsys):
    before = tmp_path / "old.context.json"
    after = tmp_path / "new.context.json"
    words = tmp_path / "sample.jsonl"
    words.write_text('{"id":"x","text":"空"}\n{"id":"y","text":"雨"}\n', encoding="utf8")
    a = ContextRule("空", "そら")
    b = ContextRule("空", "から")
    ContextDictionary([a]).save(before)
    ContextDictionary([b]).save(after)
    args = [
        "readings",
        "inspect",
        str(after),
        "--against",
        str(before),
        "--source",
        str(words),
        "--strict",
    ]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["impact"]["reprocess"] == ["x"]
    assert result["difference"]["removed"][0]["pron"] == "そら"
    after.unlink()
    ContextDictionary([a, b]).save(after)
    assert cli.main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["impact"]["conflict"] == ["x"]
    assert not result["impact"]["reprocess"]
    assert result["issues"][0]["kind"] == "conflict"


def test_multi_span(tmp_path):
    path = tmp_path / "train.jsonl"
    a = dict(
        id="a",
        text="空と雨",
        start=0,
        end=1,
        surface="空",
        pron="そら",
        approved=True,
        reason="test",
    )
    b = dict(a, start=2, end=3, surface="雨", pron="あめ", accent_type=0)

    def save(*rows):
        path.write_text("\n".join(map(json.dumps, rows)), encoding="utf8")

    save(b, a)
    samples = _training._load(path, set(), set(), allow_accent=True)
    assert _training._corpus(samples).decode() == "[空]{そら}と[雨](^あめ)\n"
    examples = training.load_examples(path, allow_accent=True)
    assert [x.id for x in examples] == ["a@2-3", "a@0-1"]
    split = training.split_examples(
        [
            *examples,
            replace(examples[1], id="b", text="木", surface="木"),
            replace(examples[1], id="c", text="海", surface="海"),
        ]
    )
    assert set(split.train) == set(examples)
    save(a, dict(a, id="b", end=2, surface="空と"))
    with pytest.raises(ValueError, match="overlapping"):
        training.load_examples(path)
    save(a, b, dict(a, id="a@0-1", text="空へ"))
    with pytest.raises(ValueError, match="duplicate ID"):
        training.load_examples(path, allow_accent=True)


def test_regression_even_if_totals_match():
    domains = {
        name: dict(
            rows={
                i: dict(
                    base=dict(strict_model=True, accepted=i != 2),
                    profile=dict(strict_model=True, accepted=True),
                )
                for i in range(2, 212)
            }
        )
        for name in ("readings_pitch", "prons_pitch")
    }
    reference = dict(sha="test", **domain_quality.snapshot(domains))
    rows = domains["prons_pitch"]["rows"]
    rows[2]["base"]["accepted"] = True
    rows[3]["base"]["accepted"] = False
    report = domain_quality.compare(domains, reference)
    assert report["losses"] == {"prons_pitch.base.accepted": [3]}
    assert report["gains"] == {"prons_pitch.base.accepted": [2]}
    with pytest.raises(ValueError, match="incompatible"):
        domain_quality.compare(domains, dict(reference, fixture_sha256="invalid"))


def test_review_unsaved_changes():
    assert "beforeunload" in PAGE
    assert PAGE.index("window.confirm") < PAGE.index("rows=data")
    assert 'download("session"' in PAGE
    assert "dirty=false" not in PAGE.split('$("save").onclick=')[-1]
