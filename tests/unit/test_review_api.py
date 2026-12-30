"""Public review helpers keep evidence and approved corrections reusable."""

from __future__ import annotations

import json

import pytest

from pymecari import ContextDictionary, ContextRule, ReadingOverride
from pymecari.review import apply, build, correction, read_rows, review


def test_review_reports_evidence_and_selects_only_resolved_changes() -> None:
    old = ContextDictionary([ContextRule("目下", "もっか")])
    new = ContextDictionary(
        [
            ContextRule("目下", "めした", right="の人"),
            ContextRule("目下", "もっか", right="の課題"),
            ContextRule("人気", "ひとけ", left="夜道に"),
            ContextRule("人気", "にんき", right="がない"),
        ]
    )
    rows = list(
        review(
            [
                {"id": "a", "text": "目下の人"},
                {"id": "b", "text": "夜道に人気がない。"},
            ],
            old,
            new,
        )
    )
    assert [(r["id"], r["reprocess"], r["conflict"]) for r in rows] == [
        ("a", True, False),
        ("b", False, True),
    ]
    assert json.loads(rows[0]["after"])[0]["rules"][0]["right"] == "の人"


def test_review_rejects_duplicate_ids() -> None:
    dictionary = ContextDictionary([])
    with pytest.raises(ValueError, match="row 2"):
        list(
            review(
                [{"id": "a", "text": "一"}, {"id": "a", "text": "二"}],
                dictionary,
                dictionary,
            )
        )


def test_review_never_selects_a_conflict_for_reprocessing() -> None:
    old = ContextDictionary([ContextRule("目下", "もっか", right="の人")])
    new = ContextDictionary(
        [
            ContextRule("目下", "めした", right="の人"),
            ContextRule("目下", "もっか", right="の人"),
        ]
    )
    rows = list(review([{"id": "a", "text": "目下の人"}], old, new))
    assert rows[0]["conflict"] is True
    assert rows[0]["reprocess"] is False


def test_apply_preserves_history_and_rejects_shadowed_correction(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    history = tmp_path / "history.jsonl"
    before = tmp_path / "before.context.json"
    dest = tmp_path / "after.context.json"
    source.write_text('{"id":"a","text":"目下の人"}\n', encoding="utf-8")
    history.write_text(
        json.dumps(
            {
                "id": "a",
                "text": "目下の人",
                "start": 0,
                "end": 2,
                "surface": "目下",
                "pron": "めした",
                "right": "の人",
                "approved": True,
                "reason": "context",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    ContextDictionary([ContextRule("目下", "もっか")]).save(before)
    apply(source, history, before, dest)
    assert ContextDictionary.load(dest).find("目下の人") == [ReadingOverride(0, 2, "めした")]
    assert read_rows(history)
    assert not (tmp_path / "after.context.json.tmp").exists()

    with pytest.raises(FileExistsError):
        apply(source, history, before, dest)


def test_build_rejects_unapproved_or_stale_history() -> None:
    base = ContextDictionary([])
    row = {
        "id": "a",
        "text": "目下の人",
        "start": 0,
        "end": 2,
        "surface": "目下",
        "pron": "めした",
        "right": "の人",
        "approved": False,
        "reason": "review",
    }
    with pytest.raises(ValueError, match="correction 1"):
        build(base, [row], [row])


def test_build_preserves_base_normalization() -> None:
    base = ContextDictionary([], normalize=True)
    row = {
        "id": "a",
        "text": "目下の人",
        "start": 0,
        "end": 2,
        "surface": "目下",
        "pron": "めした",
        "right": "の人",
        "approved": True,
        "reason": "review",
    }
    assert build(base, [row], [row]).normalize is True


def test_approved_rule_keeps_match_options() -> None:
    _, _, rule, _ = correction(
        dict(
            id="item",
            text="A12",
            surface="12",
            start=1,
            end=3,
            left="A",
            pron="じゅうに",
            approved=True,
            reason="catalog",
            priority=7,
            boundary=False,
        )
    )
    assert rule.priority == 7
    assert not rule.boundary
    assert ContextDictionary([rule]).explain("A12")[0].override is not None
