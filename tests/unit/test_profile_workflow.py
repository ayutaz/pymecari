"""Offline reading profiles and reviewer workflows."""

import hashlib
import json
from pathlib import Path

import pytest

from pymecari import ContextDictionary, ContextRule
from pymecari.cli import main
from pymecari.ipa import to_ipa
from pymecari.models import resolve_model
from pymecari.profiles import difference, inspect_rules, numeric_reading, profile
from pymecari.registry import ModelRegistry
from pymecari.training import adoption_decision, render_report


@pytest.mark.parametrize(
    ("source", "pron"),
    [
        ("2月29日", "にがつにじゅうくにち"),
        ("2025年2月29日", None),
        ("01人", None),
        ("4月31日", None),
        ("25:00", None),
        ("1,500円", "せんごひゃくえん"),
        ("3本", "さんぼん"),
        ("19時", "じゅうくじ"),
        ("300本", "さんびゃっぽん"),
        ("14時", "じゅうよじ"),
        ("４本", "よんほん"),
        ("1匹", "いっぴき"),
        ("10分", "じゅっぷん"),
        ("18:01", "じゅうはちじいっぷん"),
        ("3.04ドル", "さんてんぜろよんどる"),
        ("2人", "ふたり"),
        ("24日", "にじゅうよっか"),
        ("8件", "はっけん"),
        ("1.5人", None),
        ("10000円", "いちまんえん"),
    ],
)
def test_numbers(source, pron):
    assert numeric_reading(source) == pron


def test_groups_and_boundaries():
    d = profile(["８本です。", "11:15", "18本"], groups=["numbers", "it"])
    assert [o.pron for o in d.find("ＡＰＩは8本、APIKey、0.8本、18本。")] == [
        "えーぴーあい",
        "はっぽん",
        "じゅうはっぽん",
    ]
    assert not d.find("7本")
    assert not profile().find("この製品は人気がない")
    assert not profile().find("人気のない商品")
    assert profile().find("公園には人気の店がある")[0].pron == "にんき"
    assert profile().find("公園には人気がない")[0].pron == "ひとけ"


def test_kana_number_particle_profile_is_opt_in_and_source_scoped() -> None:
    source = "電話番号はさん、きゅう、よんです。"
    dictionary = profile([source], groups=["kana_numbers"])

    matches = dictionary.find(source)
    assert len(matches) == 1
    # The span is the original particle only. The following kana is context
    # for matching and is not consumed by the override.
    match = dictionary.explain(source)[0]
    assert match.override is not None
    assert (match.start, match.end, match.override.pron) == (4, 5, "わ")
    assert not profile(groups=["kana_numbers"]).find("学校はさんです")


def test_inspect():
    a = ContextRule("市場", "いちば")
    b = ContextRule("市場", "しじょう", right="価格", priority=-1)
    c = ContextRule("市場", "しじょう")
    assert {i["kind"] for i in inspect_rules([a, a, b, c])["issues"]} == {
        "conflict",
        "shadow",
        "duplicate",
    }
    delta = difference(ContextDictionary([a, b]), ContextDictionary([a, c]))
    assert delta["retained"] == 1
    assert delta["added"][0]["pron"] == "しじょう"


def test_commands(tmp_path: Path, capsys):
    source = tmp_path / "data.jsonl"
    source.write_text(json.dumps(dict(id="1", text="水を5杯")) + "\n", encoding="utf-8")
    base = tmp_path / "base.context.json"
    assert main(["readings", "generate", str(base), "--source", str(source)]) == 0
    assert main(["readings", "inspect", str(base)]) == 0
    assert json.loads(capsys.readouterr().out)["total"] > 1
    assert main(["readings", "generate", str(base)]) == 1
    assert ContextDictionary.load(base).find("5杯")[0].pron == "ごはい"
    page = tmp_path / "page.html"
    assert main(["readings", "page", str(page)]) == 0
    html = page.read_text(encoding="utf-8")
    assert "default-src 'none'" in html
    assert "innerHTML" not in html


def test_scored_adoption():
    row = dict(pron=True, boundary=True, accent=False)
    report = dict(
        format="pymecari-training-v1",
        changed_ids=["test"],
        phrase_changed_ids=[],
        quantization_changed_ids=[],
        quantization_phrase_changed_ids=[],
        validation_ids=["test"],
        base_sha256="a" * 64,
        sha256="b" * 64,
        scores={"test": dict(base=row.copy(), unquantized=row.copy(), candidate=row)},
    )
    assert not adoption_decision(report, required_ids=["test"]).accepted
    row["accent"] = True
    assert adoption_decision(report, expected_ids=["test"]).accepted
    assert "| accent | 1 | 0 | 0 | 1 | 1 |" in render_report(report)
    del row["accent"]
    assert not adoption_decision(report, expected_ids=["test"]).accepted
    row["accent"] = True
    report["validation_ids"].append("missing")
    assert not adoption_decision(report, expected_ids=["test"]).accepted


def test_registry(tmp_path):
    candidate = tmp_path / "candidate.bin"
    candidate.write_bytes(b"fixture")
    report = dict(
        format="pymecari-training-v1",
        model="prons_pitch",
        base_sha256=resolve_model("prons_pitch").bin_sha256,
        sha256=hashlib.sha256(b"fixture").hexdigest(),
    )
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    store = ModelRegistry(tmp_path / "local")
    store.register("a", tmp_path, description="trial")
    assert store.history()["a"]["description"] == "trial"
    (tmp_path / "report.json").write_text(json.dumps(report) + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="changed training report"):
        store.history()
    with pytest.raises(ValueError, match="already"):
        store.register("a", tmp_path)
    store.activate("a")
    with pytest.raises(ValueError, match="active"):
        store.remove("a")
    candidate.write_bytes(b"modified")
    with pytest.raises(ValueError, match="digest"):
        store.analyzer()
    store.activate(None)
    store.remove("a")
    assert not store.list()["models"]
    assert candidate.is_file()


def test_optional_ipa():
    assert to_ipa(
        ["N", "k", "o", "o", "pau", "N", "p", "I"], long_vowels=True, assimilate=True
    ) == ["ŋ", "k", "oː", "‖", "m", "p", "i̥"]


def test_cached_duplicates_keep_order(monkeypatch):
    from pymecari import cli

    records = list(enumerate(["猫", "犬", "猫"] * 60))
    expected = [cli.text_key(t) for _, t in records]
    calls = []
    original = cli.text_key

    def logged(text):
        calls.append(text)
        return original(text)

    monkeypatch.setattr(cli, "text_key", logged)
    assert cli._batch_keys(records) == expected
    assert sorted(calls) == ["犬", "猫"]
