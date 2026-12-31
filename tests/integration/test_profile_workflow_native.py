import pytest

from pymecari import ReadingOverride, TenjiConverter
from pymecari.compat.espnet import frontend
from pymecari.compat.pyopenjtalk import g2p_batch
from pymecari.profiles import profile
from pymecari.review import scan
from pymecari.tts import speech_features


@pytest.mark.model("prons_pitch")
def test_speech(get_analyzer):
    a = get_analyzer("prons_pitch")
    result = a.analyze("猫、犬。")
    vocabulary = {*speech_features(result).phones, "pau", "<s>", "</s>"}
    features = frontend(result, vocabulary, start="<s>", end="</s>")
    assert len(features.phones) == len(features.tones)
    assert features.phones[0] == "<s>"
    assert features.phones[-1] == "</s>"
    with pytest.raises(ValueError, match="vocabulary"):
        frontend(result, set())
    pair = g2p_batch(["猫、犬。", "  "], join=False, pause="|", devoice=False)
    assert "|" in pair[0]
    assert pair[1] == []
    candidates = list(scan([dict(id="a", text="今日は一日中雨だ。")], profile(), a, compare=a))
    assert candidates
    assert all(row["approved"] is False for row in candidates)


@pytest.mark.model("tenji")
def test_partial_tenji():
    with TenjiConverter() as a:
        # The basic kana vector in tests/data/tenji_cases.json comes from google/tenji.
        vector = a.japanese_to_tenji_with_overrides("愛", [ReadingOverride(0, 1, "あいうえお")])
        assert vector.output == "⠁⠃⠉⠋⠊"
        result = a.japanese_to_tenji_with_overrides(
            "今日は橋を渡った。", [ReadingOverride(3, 4, "はじ")]
        )
        assert result.reading == "きょーわ はじを わたった。"
        assert result.output == a.kana_to_tenji(result.reading).output
        assert result.source_edits[-1].destination_byte_end == len(result.reading.encode())
        assert result.source_edits[-1].source_end == len(result.source)
        with pytest.raises(ValueError, match="unaligned"):
            a.japanese_to_tenji_with_overrides("今日は橋を渡った。", [ReadingOverride(1, 2, "ひ")])
