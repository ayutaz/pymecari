from __future__ import annotations

import pytest

from pymecari import tenji


def _edits(source: str, destination: str) -> list[dict[str, object]]:
    return [
        {
            "source_index": 0,
            "old_length": len(source.encode()),
            "destination_index": 0,
            "new_length": len(destination.encode()),
            "has_change": source != destination,
        }
    ]


def test_explicit_full_reading_uses_model_free_kana_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def convert(reading: str) -> dict[str, object]:
        calls.append(reading)
        return {"output": "⠞", "edits": _edits(reading, "⠞")}

    monkeypatch.setattr(tenji, "_find_native_callable", lambda *names: convert)
    result = tenji.japanese_to_tenji_with_reading("東京", "とーきょー")

    assert calls == ["とーきょー"]
    assert result.source == "東京"
    assert result.reading == "とーきょー"
    assert result.output == "⠞"
    assert result.conversion.input == "とーきょー"
    assert result.conversion.stage == "kana_to_tenji"
    assert result.edits == result.conversion.edits
    assert result.edits[0].source_codepoint_end == len("とーきょー")


@pytest.mark.parametrize("name", ["source", "reading"])
def test_explicit_full_reading_rejects_non_text(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(
        tenji,
        "_find_native_callable",
        lambda *names: pytest.fail("native conversion must not run after validation"),
    )
    values: dict[str, object] = {"source": "東京", "reading": "とーきょー"}
    values[name] = 1
    with pytest.raises(TypeError, match=name):
        tenji.japanese_to_tenji_with_reading(values["source"], values["reading"])  # type: ignore[arg-type]


def test_explicit_reading_does_not_claim_source_offsets(monkeypatch: pytest.MonkeyPatch) -> None:
    def convert(reading: str) -> dict[str, object]:
        return {"output": "⠞", "edits": _edits(reading, "⠞")}

    monkeypatch.setattr(tenji, "_find_native_callable", lambda *names: convert)
    result = tenji.japanese_to_tenji_with_reading("各務原", "かかみがはら")

    assert result.source != result.reading
    assert result.edits[0].source_codepoint_end == len(result.reading)
    assert result.edits[0].source_codepoint_end != len(result.source)
