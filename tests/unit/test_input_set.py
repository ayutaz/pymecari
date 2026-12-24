from __future__ import annotations

from pathlib import Path

import pytest

from pymecari._input_set import InputSetError, expand_inputs, identities


def test_expand_inputs_preserves_primary_then_sorted_glob(tmp_path: Path) -> None:
    primary = tmp_path / "first.txt"
    primary.write_text("a\n", encoding="utf-8")
    (tmp_path / "part-b.txt").write_text("b\n", encoding="utf-8")
    (tmp_path / "part-a.txt").write_text("a\n", encoding="utf-8")
    got = expand_inputs(primary, [str(tmp_path / "part-*.txt")])
    assert [p.name for p in got] == ["first.txt", "part-a.txt", "part-b.txt"]
    assert [item["path"] for item in identities(got)] == [str(p.resolve()) for p in got]


def test_expand_inputs_rejects_duplicate_and_hardlink(tmp_path: Path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("a\n", encoding="utf-8")
    with pytest.raises(InputSetError, match="duplicate"):
        expand_inputs(source, [str(source)])
    linked = tmp_path / "linked.txt"
    try:
        linked.hardlink_to(source)
    except (AttributeError, OSError):
        pytest.skip("hard links are unavailable")
    with pytest.raises(InputSetError, match="hard-linked"):
        expand_inputs(source, [str(linked)])


def test_expand_inputs_rejects_missing_and_stdin(tmp_path: Path) -> None:
    with pytest.raises(InputSetError, match="stdin"):
        expand_inputs("-")
    with pytest.raises(InputSetError, match="does not exist"):
        expand_inputs(tmp_path / "missing.txt")
