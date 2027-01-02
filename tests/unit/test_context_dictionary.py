"""Literal context rules, dictionary format and combination with flat dictionaries."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pymecari import ContextDictionary, ContextRule, ReadingOverride, UserDictionary, cli


def test_context_offsets_and_precedence() -> None:
    rules = (
        ContextRule("目下", "もっか"),
        ContextRule("目下", "めした", right="の人", accent_type=0),
        ContextRule("目下", "もっか", right="の"),
    )
    text = "📖目下の人と目下の課題"
    expected = [ReadingOverride(1, 3, "めした", 0), ReadingOverride(6, 8, "もっか")]
    for order in (rules, reversed(rules)):
        d = ContextDictionary(order)
        assert d.find(text) == expected
        assert d.explain(text)[0].rules == (rules[1],)
        assert d.find("目下") == [ReadingOverride(0, 2, "もっか")]
        assert d.find("目 下") == []


def test_nfkc_keeps_ideographic_variation_selector_in_the_matched_span() -> None:
    # U+E0100 is a variation selector supplementary character. It must stay
    # with its base character when normalized rule offsets are reported.
    text = "葛\U000e0100飾"
    dictionary = ContextDictionary([ContextRule("葛", "かつ")], normalize=True)

    matches = dictionary.explain(text)

    assert len(matches) == 1
    assert matches[0].start == 0
    assert matches[0].end == 2
    assert text[matches[0].start : matches[0].end] == "葛\U000e0100"


def test_left_and_right_context_must_both_match() -> None:
    d = ContextDictionary([ContextRule("人気", "ひとけ", left="夜道に", right="がない")])
    assert d.find("夜道に人気がない。") == [ReadingOverride(3, 5, "ひとけ")]
    for text in ("人気がない", "夜道に人気", "夜道に 人気がない", "夜道に人気がある"):
        assert not d.find(text)


def test_conflicting_ties_reserve_the_span_without_guessing() -> None:
    rules = [
        ContextRule("人気", "ひとけ", left="に"),
        ContextRule("人気", "にんき", right="が"),
        ContextRule("人気", "にんき"),
        ContextRule("人", "ひと"),
        ContextRule("気", "き"),
    ]
    d = ContextDictionary(rules)
    assert d.find("に人気が") == []
    (match,) = d.explain("に人気が")
    assert (match.start, match.end, match.override) == (1, 3, None)
    assert match.rules == tuple(rules[:2])
    assert d.find("人気") == [ReadingOverride(0, 2, "にんき")]


def test_same_pron_with_unknown_and_flat_accents_is_a_conflict() -> None:
    left = ContextRule("橋", "はし", left="に")
    right = ContextRule("橋", "はし", right="を", accent_type=0)
    assert ContextDictionary([left, right]).find("に橋を") == []
    same = ContextRule("橋", "はし", right="を")
    assert ContextDictionary([left, same]).find("に橋を") == [ReadingOverride(1, 2, "はし")]


def test_longest_eligible_surface_and_non_consuming_context() -> None:
    d = ContextDictionary(
        [
            ContextRule("東京都", "とーきょーと", right="庁"),
            ContextRule("東京", "とーきょー"),
            ContextRule("都", "と", left="東京"),
        ]
    )
    assert d.find("東京都庁") == [ReadingOverride(0, 3, "とーきょーと")]
    assert d.find("東京都") == [ReadingOverride(0, 2, "とーきょー"), ReadingOverride(2, 3, "と")]


def test_deterministic_snapshot_and_cli_fingerprint(tmp_path: Path) -> None:
    entries = [ContextRule("人気", "ひとけ", right="のない")]
    d = ContextDictionary(entries)
    entries.clear()
    path = d.save(tmp_path / "sub" / "words.context.json")
    loaded, digest = cli._load_user_dict(str(path))
    assert isinstance(loaded, ContextDictionary)
    assert list(loaded) == list(d)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert loaded.save(tmp_path / "copy").read_bytes() == path.read_bytes()
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert (
            list(pool.map(loaded.find, ["人気のない"] * 9))
            == [[ReadingOverride(0, 2, "ひとけ")]] * 9
        )
    path.write_text("人気\tにんき\n", encoding="utf-8")
    flat = path.rename(tmp_path / "words.tsv")
    assert isinstance(cli._load_user_dict(str(flat))[0], UserDictionary)


@pytest.mark.parametrize(
    "entry",
    [
        {},
        None,
        {"surface": "人気", "pron": "にんき", "left": 42},
        {"surface": "人気", "pron": "にんき", "accent_type": False},
        {"surface": "人気", "pron": "にんき", "right": "\n"},
        {"surface": "人気", "pron": "にんき", "rigth": "の"},
        {"surface": " 人気", "pron": "にんき"},
        {"surface": "人気", "pron": "に!んき"},
    ],
)
def test_invalid_rule_reports_rule_number(tmp_path: Path, entry: object) -> None:
    path = tmp_path / "bad.context.json"
    path.write_text(
        json.dumps({"format": "pymecari-context-v1", "rules": [entry]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="rule 1"):
        ContextDictionary.load(path)


def test_reject_ambiguous_json_and_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "words.context.json"
    path.write_text('{"format":"pymecari-context-v1","rules":[],"rules":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key"):
        ContextDictionary.load(path)
    with pytest.raises(ValueError, match="duplicate context rule"):
        ContextDictionary([ContextRule("人気", "ひとけ")] * 2)
    path.write_text('{"format":"future","rules":[]}', encoding="utf-8")
    assert cli.main(["analyze", "人気", "--user-dict", str(path)]) == 2


def test_failed_save_keeps_previous_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "words.context.json"
    path.write_bytes(b"original")

    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pymecari._context.os.replace", fail)
    with pytest.raises(OSError, match="disk full"):
        ContextDictionary([]).save(path)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]
