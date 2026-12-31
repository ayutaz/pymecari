import pytest

from pymecari.profiles import numeric_reading, profile


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-3度", "まいなすさんど"),
        ("08時", "はちじ"),
        ("1日中", "いちにちじゅう"),
        ("令和元年", "れいわがんねん"),
        ("平成32年", None),
        ("3週間", "さんしゅうかん"),
        ("1日間", "いちにちかん"),
        ("6階", "ろっかい"),
        ("3足", "さんぞく"),
        ("10Mbps", "じゅうめがびーぴーえす"),
        ("2〜3本", "にほんからさんぼん"),
        ("0.5%", "ぜろてんごぱーせんと"),
        ("3銭", "さんせん"),
        ("1,000,000,000円", "じゅうおくえん"),
    ],
)
def test_extended_amounts(text, expected):
    assert numeric_reading(text) == expected
    assert [m.pron for m in profile([text]).find(text)] == ([expected] if expected else [])


def test_partial():
    rules = profile(["3本", "4月", "31日", "3度", "5分", "12時"])
    for text in (
        "-3本",
        "4月31日",
        "人気のない道具",
        "X100-2",
        "https://API.com",
        "API＠test",
        "12時65分",
        "-3度",
    ):
        assert not rules.find(text), text
    assert rules.find("生物学")[0].pron == "せいぶつ"
    assert rules.find("人気のない道を歩く")[0].pron == "ひとけ"


def test_explicit_sets():
    d = profile(iter(["v1.2.0", "3本"]), groups=["versions", "numbers", "symbols", "people"])
    assert [m.pron for m in d.find("髙橋、X100-2、v1.2.0、3本😊")] == [
        "たかはし",
        "えっくすひゃくのに",
        "ぶいいちてんにてんぜろ",
        "さんぼん",
        "えがお",
    ]


def test_merge_usage_and_import(tmp_path):
    from pymecari.profiles import import_rules, merge, usage

    first = tmp_path / "one.tsv"
    second = tmp_path / "two.csv"
    first.write_text("surface\tpron\n東京\tとうきょう\n", encoding="utf-8")
    second.write_text("surface,pron,accent_type\n東京,とーきょー,0\n", encoding="utf-8")
    combined = merge(import_rules(first), import_rules(second))
    assert combined.find("東京")[0].accent_type == 0
    assert usage(combined, ["東京"]) == {"hits": [0, 1], "unused": [1], "conflicts": 0}


def test_splits_and_import(tmp_path):
    from pymecari.training import audit_examples, load_examples, split_examples

    path = tmp_path / "train.csv"
    path.write_text(
        "id,text,surface,start,end,pron,approved,reason\n1,空が青い,空,0,1,そら,true,test\n2,空の色,空,0,1,そら,true,test\n3,本を読む,本,0,1,ほん,true,test\n4,晴れ,晴れ,0,2,はれ,true,test\n",
        encoding="utf-8",
    )
    data = load_examples(path)
    assert audit_examples(data)["counts"]["空"] == 2
    splits = split_examples(data)
    assert split_examples(reversed(data)) == splits
    assert {r.id for r in splits.train} == {"1", "2"}
    assert len(splits.dev) == len(splits.holdout) == 1
    with pytest.raises(ValueError, match="independent"):
        split_examples(data[:2])


def test_cache_transfer(tmp_path, monkeypatch, capsys):
    import hashlib
    from dataclasses import replace

    from pymecari import models
    from pymecari.cli import main

    root = tmp_path / "cache"
    monkeypatch.setenv("PYMECARI_CACHE_DIR", str(root))
    spec = replace(
        models.resolve_model("prons_pitch"), size=4, sha256=hashlib.sha256(b"test").hexdigest()
    )
    monkeypatch.setitem(models.MODELS, "prons_pitch", spec)
    src = models.model_path(spec)
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"test")
    folder = tmp_path / "bundle"
    assert main(["cache", "export", spec.name, "--directory", str(folder)]) == 0
    assert main(["cache", "remove", spec.name]) == 0
    assert src.is_file()
    assert main(["cache", "remove", spec.name, "--apply"]) == 0
    assert not src.exists()
    assert main(["cache", "import", spec.name, "--directory", str(folder)]) == 0
    assert src.read_bytes() == b"test"
    src.write_bytes(b"bad")
    assert main(["cache", "inspect", spec.name]) == 1
    assert "invalid" in capsys.readouterr().out


def test_domains():
    from scripts.ci.domain_quality import fixtures

    data = fixtures()
    assert len(data) == 210
    assert any(r["unseen"] for r in data)


def test_era_transitions():
    accepted = {
        "令和元年5月1日": "れいわがんねんごがつついたち",
        "平成31年4月30日": "へいせいさんじゅういちねんしがつさんじゅうにち",
        "昭和64年1月7日": "しょうわろくじゅうよねんいちがつなのか",
    }
    rejected = ["令和元年4月30日", "平成31年5月1日", "昭和64年1月8日", "令和5年2月29日"]
    rules = profile(
        [
            *accepted,
            *rejected,
            "平成31年",
            "31年5月1日",
            "5月1日",
            "4月30日",
            "昭和64年",
            "令和元年",
            "8日",
        ]
    )
    for text, expected in accepted.items():
        assert [m.pron for m in rules.find(text)] == [expected]
    for text in rejected:
        assert numeric_reading(text) is None
        assert not rules.find(text)
