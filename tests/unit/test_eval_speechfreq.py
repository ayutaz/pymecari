from __future__ import annotations

from benchmarks.eval_speechfreq import target_match


def _row() -> dict[str, object]:
    return {
        "prefix_kana": "あさに",
        "reading": "ひだりごえ",
        "suffix_kana": "をみた",
    }


def test_speechfreq_target_match_accepts_correct_context() -> None:
    assert target_match(_row(), "あさにひだりごえをみた")


def test_speechfreq_target_match_rejects_target_error() -> None:
    assert not target_match(_row(), "あさにみぎごえをみた")


def test_speechfreq_target_match_ignores_error_outside_target() -> None:
    assert target_match(_row(), "あしたひだりごえをみた")
