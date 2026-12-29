from __future__ import annotations

import pytest

import pymecari
from pymecari.compat import pyopenjtalk as bridge


def test_shapes_without_native(monkeypatch):
    from types import SimpleNamespace

    tokens = [
        SimpleNamespace(surface="東京", pron="とーきょー"),
        SimpleNamespace(surface="。", pron=""),
    ]
    result = SimpleNamespace(tokens=tokens)
    monkeypatch.setattr(bridge, "analyze", lambda text, model: result)
    monkeypatch.setattr(bridge, "to_phonemes", lambda result, devoice: ["t", "o", "o"])
    assert bridge.g2p("東京。", True, False) == ["トーキョー", "。"]
    assert bridge.g2p("東京。", kana=True) == "トーキョー。"
    assert bridge.g2p("東京。", join=False) == ["t", "o", "o"]
    assert bridge.g2p("東京。") == "t o o"
    assert bridge.g2p("") == ""
    assert bridge.g2p("  ", join=False) == []
    with pytest.raises(TypeError):
        bridge.g2p(None)


ROW = "東京,,,1,名詞,一般,*,*,*,*,東京,トウキョウ,トーキョー,0/4,*"


def test_preview(tmp_path):
    path = tmp_path / "words.csv"
    path.write_text(ROW, encoding="utf-8-sig")
    report = bridge.import_user_dictionary(path)
    assert report.accepted == 1
    assert "differs" in report.warnings[1]
    assert list(tmp_path.iterdir()) == [path]
    out = report.dictionary.save(tmp_path / "user.tsv")
    assert "東京\tとーきょー\t0" in out.read_text(encoding="utf8")
    assert isinstance(pymecari.UserDictionary.load(out), pymecari.UserDictionary)


@pytest.mark.parametrize(
    "value",
    [
        "",
        ROW + "\n" + ROW,
        ROW.replace("0/4", "5/4"),
        ROW.replace("0/4", "0/3"),
        ROW.replace("0/4", "*"),
        ROW.replace("トーキョー", "abc"),
        ROW + ",extra",
        '"東京',
    ],
)
def test_bad_rows(tmp_path, value):
    path = tmp_path / "words.csv"
    path.write_text(value, encoding="utf8")
    with pytest.raises(ValueError, match=r"line|empty"):
        bridge.import_user_dictionary(path)
    with pytest.raises(ValueError, match="compiled"):
        bridge.import_user_dictionary(tmp_path / "user.dic")
