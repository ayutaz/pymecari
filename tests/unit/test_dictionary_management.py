from __future__ import annotations

import pytest

from pymecari import UserDictionary


def test_csv_load_accepts_bom_quoting_comments_and_empty_lines(tmp_path) -> None:
    path = tmp_path / "dict.csv"
    path.write_text(
        '\ufeff# comment\n\n"東京,駅","とうきょうえき",0\n"刃","じん",\n',
        encoding="utf-8",
    )

    dictionary = UserDictionary.load(path)

    assert list(dictionary) == [
        ("東京,駅", "とうきょうえき", 0),
        ("刃", "じん", None),
    ]
    assert [(x.start, x.end, x.pron, x.accent_type) for x in dictionary.find("東京,駅と刃")] == [
        (0, 4, "とうきょうえき", 0),
        (5, 6, "じん", None),
    ]


def test_load_duplicate_policy_is_explicit(tmp_path) -> None:
    path = tmp_path / "dict.tsv"
    path.write_text("京都\tきょうと\n京都\tみやこ\t1\n", encoding="utf-8")

    # The historical add/constructor behaviour is last entry wins.
    assert list(UserDictionary.load(path)) == [("京都", "みやこ", 1)]
    with pytest.raises(ValueError, match="duplicate surface"):
        UserDictionary.load(path, duplicate="error")
    with pytest.raises(ValueError, match="duplicate"):
        UserDictionary.load(path, duplicate="invalid")


def test_load_rejects_malformed_csv_and_wrong_columns(tmp_path) -> None:
    malformed = tmp_path / "bad.csv"
    malformed.write_text('"京都,きょうと\n', encoding="utf-8")
    with pytest.raises(ValueError, match="malformed csv"):
        UserDictionary.load(malformed)

    wrong_columns = tmp_path / "wrong.csv"
    wrong_columns.write_text("京都,きょうと,0,extra\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected 2 or 3 csv columns"):
        UserDictionary.load(wrong_columns)

    empty_surface = tmp_path / "empty.tsv"
    empty_surface.write_text("\tあ\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid surface"):
        UserDictionary.load(empty_surface)


def test_save_round_trips_csv_and_tsv_atomically(tmp_path) -> None:
    dictionary = UserDictionary(
        [("東京,駅", "とうきょうえき", 0), ("刃", "じん"), ("空", "そら", None)]
    )
    csv_path = tmp_path / "nested" / "dict.csv"
    tsv_path = tmp_path / "dict.tsv"

    assert dictionary.save(csv_path) == csv_path
    assert csv_path.read_bytes().startswith(b'"')
    assert UserDictionary.load(csv_path).find("東京,駅") == dictionary.find("東京,駅")

    assert dictionary.save(tsv_path) == tsv_path
    assert UserDictionary.load(tsv_path).find("東京,駅") == dictionary.find("東京,駅")
    assert tsv_path.read_text(encoding="utf-8").endswith("\n")


def test_snapshot_updates_and_removal_do_not_mutate_original() -> None:
    original = UserDictionary({"東京": "とうきょう", "刃": "やいば"})
    snapshot = original.snapshot()
    replaced = snapshot.with_entry("東京", "とーきょー", 2)
    added = replaced.updated({"鬼": ("おに", 1)})
    removed = added.without("刃")

    assert list(original) == [("東京", "とうきょう", None), ("刃", "やいば", None)]
    assert list(snapshot) == list(original)
    assert list(replaced) == [("東京", "とーきょー", 2), ("刃", "やいば", None)]
    assert list(added) == [
        ("東京", "とーきょー", 2),
        ("刃", "やいば", None),
        ("鬼", "おに", 1),
    ]
    assert list(removed) == [("東京", "とーきょー", 2), ("鬼", "おに", 1)]
    assert "刃" in original
    assert "刃" not in removed
    assert removed.without("missing") is not removed


def test_save_rejects_unknown_format(tmp_path) -> None:
    dictionary = UserDictionary({"東京": "とうきょう"})
    with pytest.raises(ValueError, match="format"):
        dictionary.save(tmp_path / "dict.txt", format="json")
    with pytest.raises(ValueError, match="format"):
        UserDictionary.load(tmp_path / "missing", format="json")
